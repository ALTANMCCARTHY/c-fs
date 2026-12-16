#!/usr/bin/env python3
"""Finalize v0.56 rollback, campaign state, milestone and verified evidence ZIP."""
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
O = E / 'results/ast_ack5_nonopen_robustness'
NOW = datetime.now(timezone(timedelta(hours=8))).isoformat()
EXPECTED = {
    R / 'paper/main.pdf': '3a968e919b96aaedb7dca45bbb7677e2f77bb7f24fe20643b27642bf4589f542',
    R / 'paper/main.tex': '6e5f2381578cadba81ee0c97efeb58ad9da401983e14e0d053879572eeea6b3d',
    R / '论文初稿_零配合多Agent写时协调.md': '97892b639e499d5ad4605e65462b34aa1fbf9fbc77d44e90137abe1226061ced',
    R / 'paper/visual_review_v56.json': 'be3697c39a65e70fc7f6e467d437b6d36b3eb2fa35d0ea0f376ed0668e3e0263',
    R / 'paper/audit_v56.json': '18a056a2bbee85d167563d4592ac8097d69097846ae0bf2725fd83d644785e82',
    O / 'formal01/runs.jsonl': 'ee457518771400ddff76e58fc8e50ae68b593a86d5f3469141c2d58556ee2b19',
    O / 'formal01/summary.json': '29924ea86d0c76af33cb73649a875f66995a80cf6a7900aa49c1017f9c36eb39',
    O / 'formal01/INDEPENDENT_AUDIT.json': 'f72681bdb5cfac334ee3f9591d72d76d5da5c02d65ff6bd2558aa5f29d8d90a9',
}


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


for path, expected in EXPECTED.items():
    if sha(path) != expected:
        raise RuntimeError(f'final release anchor mismatch: {path}: {sha(path)}')
summary = load(O / 'formal01/summary.json')
independent = load(O / 'formal01/INDEPENDENT_AUDIT.json')
visual = load(R / 'paper/visual_review_v56.json')
audit = load(R / 'paper/audit_v56.json')
assert summary['status'] == 'passed' and summary['checks_passed'] == summary['checks_total'] == 1626
assert independent['status'] == 'passed' and independent['checks_passed'] == independent['checks_total'] == 4288
assert visual['status'] == 'passed' and visual['checks_passed'] == visual['checks_total'] == 8
assert audit['status'] == 'passed' and audit['checks_passed'] == audit['checks_total'] == 469

rollbacks = {
    R / 'paper/main_v56.pdf': R / 'paper/main.pdf',
    R / 'paper/main_v56.tex': R / 'paper/main.tex',
    E / 'results/chinese_draft_v56.md': R / '论文初稿_零配合多Agent写时协调.md',
}
for destination, source in rollbacks.items():
    if destination.exists():
        raise FileExistsError(f'refusing to overwrite rollback: {destination}')
    shutil.copy2(source, destination)
    if sha(destination) != sha(source):
        raise RuntimeError(f'rollback copy mismatch: {destination}')

paper_update = {
    'schema': 'paper-v56-release-v1', 'created_at': NOW, 'status': 'passed', 'version': 'v0.56',
    'cmu': {'path': 'paper/main.pdf', 'pages': 82, 'sha256': sha(R / 'paper/main.pdf'),
            'tex_sha256': sha(R / 'paper/main.tex'), 'build_log': 'experiments/campaign/logs/paper-v56-build-04.log',
            'build_diagnostics': visual['build_diagnostics']},
    'chinese': {'path': '论文初稿_零配合多Agent写时协调.md', 'sha256': sha(R / '论文初稿_零配合多Agent写时协调.md')},
    'visual': {'path': 'paper/visual_review_v56.json', 'checks': '8/8', 'sha256': sha(R / 'paper/visual_review_v56.json'),
               'pages': [p['page'] for p in visual['pages']], 'geometry_pages': 82},
    'joint_audit': {'path': 'paper/audit_v56.json', 'checks': '469/469', 'sha256': sha(R / 'paper/audit_v56.json'),
                    'first_failed_audit_preserved': 'paper/audit_v56_failed01.json'},
    'mechanism': {'seed': 2026121029, 'raw_records': 320, 'real_gated_writes': 704,
                  'scored_decisions_per_arm': 192, 'ack5_missed_refusal': 0, 'ack5_false_refusal': 0,
                  'ack4_missed_refusal': 72, 'ack4_false_refusal': 24,
                  'formal_checks': '1626/1626', 'independent_checks': '4288/4288',
                  'artifact_files_rehashed': 5760,
                  'raw_sha256': sha(O / 'formal01/runs.jsonl'), 'summary_sha256': sha(O / 'formal01/summary.json'),
                  'independent_audit_sha256': sha(O / 'formal01/INDEPENDENT_AUDIT.json')},
    'development': {'development01': '96 writes; 235/259; collector-only failure preserved',
                    'development02': '96 writes; 259/259; excluded from formal denominator'},
    'layout_history': ['initial hash overfull corrected', 'table moved after result paragraph',
                       'abstract compressed without changing results', 'layout01/layout02 PDFs and pending reports preserved'],
    'rollbacks': {str(p.relative_to(R)): sha(p) for p in rollbacks},
    'v55_rollback_unchanged': True, 'ack5_promoted': False, 'stable_default_modified': False,
    'real_agent': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None, 'pi_obs': None},
    'scope': 'Selected lexical cases and finite mechanism paths only; no arbitrary-schedule, population, hard-link-repair or real-Agent claim.',
}
dump(O / 'formal01/PAPER_UPDATE.json', paper_update)

milestone = f'''# v0.56 里程碑：ACK5 非 open／别名／并发／TTL 配对稳健性

时间：{NOW}

## 新实测

- 固定 seed=`2026121029`；独立预注册授权 **52/52**，16 个新鲜静态差分符合预言。正式 **320 条记录、704 次真实 `LD_PRELOAD` 写入**，覆盖四种非 open API、direct／符号链接、AB／BA 并发 close 与 early／pending／late TTL。
- 每臂 352 次写入、192 个计分决策。ACK5：120 应拒、72 放行、**0 漏拒、0 误拒**；ACK4：72 应拒、120 放行，保留预注册 **72 漏拒、24 误拒**。stale OCC 与 late 无租约写入不冒充 AST 冲突。
- 正式检查 **1626/1626**；独立审计 **4288/4288**，重读 **5,760** 个证据文件，审计新增写入为 0。
- 开发首轮 96 次写入的 **235/259** 收集器失败完整保留，修正后 96 次 **259/259**；两轮均不进入正式分母。

## 论文与边界

- CMU／中文升级 **v0.56**；CMU **82 页**，构建零 Warning／Overfull／Underfull／undefined／Error，82 页几何无异常，定向视觉 **8/8**，联合审计 **469/469**。
- 初次中文锚点更新失败、首轮 hash 溢出、表格浮动顺序、摘要溢出及首轮 468/469 审计器预期错误均保留并修复；v0.55 与 v0.56 回退副本冻结。
- 结论只覆盖八类选定案例和有限调度，不是总体显著性、任意调度活性、硬链接修复、ACK5 晋升或真实 Agent 结果。真实 Agent 全部指标继续为空。

## 关键哈希

- raw：`{sha(O / 'formal01/runs.jsonl')}`
- summary：`{sha(O / 'formal01/summary.json')}`
- 独立审计：`{sha(O / 'formal01/INDEPENDENT_AUDIT.json')}`
- CMU PDF：`{sha(R / 'paper/main.pdf')}`
- CMU TeX：`{sha(R / 'paper/main.tex')}`
- 中文：`{sha(R / '论文初稿_零配合多Agent写时协调.md')}`
- 视觉：`{sha(R / 'paper/visual_review_v56.json')}`
- 联合审计：`{sha(R / 'paper/audit_v56.json')}`
'''
(E / 'results/MILESTONE_v56.md').write_text(milestone, encoding='utf-8')

handoff = f'''# v0.56 复现与接续说明

1. 正式入口：`experiments/results/ast_ack5_nonopen_robustness/formal01/PREREGISTRATION.json`；预注册独立授权为 `PREREGISTRATION_AUDIT.json`，52/52 且正式写入前完成。
2. 机制 raw：`formal01/runs.jsonl`，320 条 JSONL、704 次真实写入；汇总为 `formal01/summary.json`，1626/1626。
3. 独立证据审计：`formal01/INDEPENDENT_AUDIT.json`，4288/4288，5,760 个文件重读；审计不再执行写入门禁。
4. 开发失败链：`development01/summary.json` 与 `DEVELOPMENT_FAILURE_ANALYSIS.json` 保留 235/259；`development02/summary.json` 为修正后的 259/259。不得把两轮 192 次开发写入加入正式 704 次分母。
5. 论文当前版本为 v0.56：`paper/main.pdf`、`paper/main.tex`、中文主稿、`paper/visual_review_v56.json`、`paper/audit_v56.json`。回退副本为 `paper/main_v56.pdf`、`paper/main_v56.tex`、`experiments/results/chinese_draft_v56.md`；v0.55 回退不变。
6. 首轮 468/469 联合审计保留在 `paper/audit_v56_failed01.json`，只修审计器对 per-matrix 明细的预期，最终 469/469。布局初版与中间版 PDF／pending 报告同样保留，不作为当前版本交付。
7. ACK5 未晋升，稳定默认未改；真实 Agent 的 CIR／Δ／Π／Π_obs 仍为空。后续可扩展非顺序交叉调度和租约规模交互，但不得把本次有限路径结果外推为一般活性或真实任务效果。
'''
(E / 'results/HANDOFF_v56.md').write_text(handoff, encoding='utf-8')

with (E / 'campaign/research_log.md').open('a', encoding='utf-8') as f:
    f.write(f'''\n# 里程碑：ACK5 非 open／别名／并发／TTL 配对稳健性与 v0.56（{NOW}）\n\n- 开发01 实际执行 96 次写入，235/259；24 条失败全部定位于收集器只扫描 `rejects-*`，真实 close、trace、最终字节和物理拒绝文件均正确。失败分析冻结后，只修收集器，开发02 96 次写入 259/259；两轮均排除正式分母。\n- 正式预注册 seed=2026121029，16 个静态预检与独立授权 **52/52** 先于写入。正式 **320 条、704 次真实写入**：single/concurrent/TTL=128/384/192；每臂 192 个计分决策，ACK5 漏拒／误拒=0／0，ACK4=72／24。正式检查 **1626/1626**，独立 **4288/4288**、5,760 文件重读通过，审计新增写入 0。\n- CMU／中文升级 **v0.56**，CMU **82 页**，视觉 **8/8**，联合审计 **469/469**。首轮 468/469 仅审计器漏写 per-matrix 预期，报告保留；摘要溢出和表格前浮均经实际重编译与逐页复核修正。\n- ACK5 未晋升，稳定默认未改，真实 Agent 全部 null；不重跑历史矩阵，不创建新 cron。14 天战役主任务继续。\n''')
with (E / 'campaign/daily/2026-12-10.md').open('a', encoding='utf-8') as f:
    f.write(f'''\n## v0.56 非 open 配对稳健性闭合（{NOW[11:16]}）\n\n- 新增正式 **704 次真实写入／320 条记录**，ACK5 每臂 192 个计分决策零漏拒／零误拒，ACK4 保留 72／24 差分错误；独立预注册 **52/52**、正式 **1626/1626**、独立审计 **4288/4288** 与 5,760 文件重读通过。\n- 开发 235/259 收集器失败及修正后 259/259 均保留且排除正式分母。CMU／中文 v0.56，82 页、视觉 **8/8**、联合审计 **469/469**。ACK5 未晋升，真实 Agent=null，战役继续。\n''')

qpath = E / 'campaign/queue.json'
queue = load(qpath)
task = next(t for t in queue['tasks'] if t['id'] == 'ast-ack5-nonopen-robustness-v56')
task.update(status='completed', completed_at=NOW, attempts=1,
            summary='704 paired real writes, 320 records, ACK5 0 missed/false over 192 scored decisions, ACK4 72/24 differential; 52/52 preregistration, 1626/1626 formal, 4288/4288 independent; v0.56 82 pages, visual 8/8, joint 469/469; unpromoted, real Agent null')
counts = {s: sum(t['status'] == s for t in queue['tasks']) for s in ('completed', 'in_progress', 'pending')}
queue['counts'] = counts
queue['queue_counts'] = counts
queue['updated_at'] = NOW
atomic_json(qpath, queue)

next_task = 'Extend robustness only where new evidence is possible: adversarial interleavings beyond ordered closes and lease-scale interactions; preserve v0.56 anchors and keep real-Agent cells null'
hp_path = E / 'campaign/heartbeat.json'
heartbeat = load(hp_path)
heartbeat.update(updated_at=NOW, timestamp=NOW, last_tick=NOW, iteration=heartbeat.get('iteration', 89) + 1,
                 status='completed_ack5_nonopen_v56_next_adversarial_interleavings', active=[], queue=counts,
                 queue_counts=counts, next_task=next_task,
                 process_recovery={'unexpected_experiment_processes': 0, 'defunct_processes': 0,
                                   'checked_at': NOW, 'action': 'formal matrix and audits completed; no interrupted writer process'})
heartbeat['papers'] = {'cmu_pdf': 'paper/main.pdf', 'cmu_pdf_sha256': sha(R / 'paper/main.pdf'),
                       'cmu_tex_sha256': sha(R / 'paper/main.tex'), 'chinese_sha256': sha(R / '论文初稿_零配合多Agent写时协调.md'),
                       'pages': 82, 'version': 'v0.56', 'audit': 'paper/audit_v56.json',
                       'audit_sha256': sha(R / 'paper/audit_v56.json'), 'visual': 'paper/visual_review_v56.json',
                       'visual_sha256': sha(R / 'paper/visual_review_v56.json'), 'checks': '469/469', 'visual_checks': '8/8'}
heartbeat['experiment_anchor'] = {'robustness_raw': 'experiments/results/ast_ack5_nonopen_robustness/formal01/runs.jsonl',
                                  'robustness_summary': 'experiments/results/ast_ack5_nonopen_robustness/formal01/summary.json',
                                  'robustness_independent_audit': 'experiments/results/ast_ack5_nonopen_robustness/formal01/INDEPENDENT_AUDIT.json',
                                  'ack5_promoted': False, 'real_agent': 'all null'}
heartbeat.setdefault('progress_history', []).append(f'{NOW} v0.56闭合：704次真实写入，ACK5 0漏拒/0误拒，ACK4 72/24；52/52、1626/1626、4288/4288，82页，视觉8/8，联合469/469；未晋升，真实Agent=null')
atomic_json(hp_path, heartbeat)
rec_path = E / 'campaign/recovery.json'
recovery = load(rec_path)
recovery.update(updated_at=NOW, task='ast-ack5-nonopen-robustness-v56',
                status='completed_ack5_nonopen_v56_next_adversarial_interleavings', active=[], queue=counts,
                next_task=next_task, process_recovery=heartbeat['process_recovery'], papers=heartbeat['papers'])
recovery.setdefault('history', []).append(heartbeat['progress_history'][-1])
atomic_json(rec_path, recovery)

payload: dict[str, Path] = {}
def add(arc: str, path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(path)
    if arc in payload:
        raise ValueError(f'duplicate archive member: {arc}')
    payload[arc] = path

for arc, path in {
    'paper/main.pdf': R / 'paper/main.pdf', 'paper/main.tex': R / 'paper/main.tex',
    'paper/chinese.md': R / '论文初稿_零配合多Agent写时协调.md',
    'paper/audit_v56.json': R / 'paper/audit_v56.json',
    'paper/audit_v56_failed01.json': R / 'paper/audit_v56_failed01.json',
    'paper/visual_review_v56.json': R / 'paper/visual_review_v56.json',
    'paper/visual_review_v56_layout01.json': R / 'paper/visual_review_v56_layout01.json',
    'paper/visual_review_v56_layout02.json': R / 'paper/visual_review_v56_layout02.json',
    'results/MILESTONE_v56.md': E / 'results/MILESTONE_v56.md', 'results/HANDOFF_v56.md': E / 'results/HANDOFF_v56.md',
}.items():
    add(arc, path)
for page in visual['pages']:
    add(f"paper/preview/page-{page['page']:03d}.png", Path(page['image']))
for name in ('PREREGISTRATION.json', 'PREREGISTRATION_AUDIT.json', 'STATIC_PREFLIGHT.json', 'runs.jsonl',
             'summary.json', 'INDEPENDENT_AUDIT.json', 'PAPER_UPDATE_PREBUILD.json', 'PAPER_UPDATE.json'):
    add(f'formal01/{name}', O / 'formal01' / name)
for dev in ('development01', 'development02'):
    for name in ('PREREGISTRATION.json', 'STATIC_PREFLIGHT.json', 'runs.jsonl', 'summary.json'):
        add(f'{dev}/{name}', O / dev / name)
add('development01/DEVELOPMENT_FAILURE_ANALYSIS.json', O / 'development01/DEVELOPMENT_FAILURE_ANALYSIS.json')
for name in ('ast_ack5_nonopen_robustness.py', 'ast_ack5_nonopen_robustness_audit.py',
             'update_paper_v56_ack5_nonopen.py', 'visual_review_v56.py', 'finalize_visual_v56.py',
             'audit_cmu_v56.py', 'finalize_release_v56.py'):
    add(f'code/{name}', E / 'pipeline' / name)
for name in ('ack5-nonopen-development01-prereg.log', 'ack5-nonopen-development01-run.log',
             'ack5-nonopen-development02-prereg.log', 'ack5-nonopen-development02-run.log',
             'ack5-nonopen-formal01-prereg.log', 'ack5-nonopen-formal01-prereg-audit.log',
             'ack5-nonopen-formal01-prereg-audit-02.log', 'ack5-nonopen-formal01-run.log',
             'ack5-nonopen-formal01-independent-audit.log', 'paper-v56-update.log', 'paper-v56-update-02.log',
             'paper-v56-build.log', 'paper-v56-build-02.log', 'paper-v56-build-03.log', 'paper-v56-build-04.log',
             'paper-v56-visual.log', 'paper-v56-visual-02.log', 'paper-v56-visual-03.log',
             'paper-v56-visual-finalize.log', 'paper-v56-joint-audit.log', 'paper-v56-joint-audit-02.log'):
    add(f'logs/{name}', E / 'campaign/logs' / name)
for name in ('queue.json', 'heartbeat.json', 'recovery.json', 'research_log.md', 'daily/2026-12-10.md'):
    add(f'campaign/{name}', E / 'campaign' / name)

credential_hits = [arc for arc in payload if any(x in arc.lower() for x in ('.env', 'id_rsa', 'credential', 'cookie', 'secret', 'token'))]
if credential_hits:
    raise RuntimeError(f'credential-like archive paths: {credential_hits}')
entries = []
for arc, path in sorted(payload.items()):
    tier = ('mechanism_raw' if arc.endswith('runs.jsonl') else 'development' if arc.startswith('development')
            else 'code' if arc.startswith('code/') else 'log' if arc.startswith('logs/')
            else 'campaign' if arc.startswith('campaign/') else 'paper' if arc.startswith('paper/')
            else 'mechanism_audit')
    entries.append({'archive_path': arc, 'source_path': str(path), 'bytes': path.stat().st_size,
                    'sha256': sha(path), 'evidence_tier': tier})
manifest = {
    'schema': 'ack5-v56-evidence-manifest-v1', 'created_at': NOW, 'payload_files': len(entries),
    'payload_bytes': sum(e['bytes'] for e in entries), 'members': entries,
    'formal_real_gated_writes': 704, 'development_writes_excluded': 192,
    'ack5_promoted': False, 'real_agent': paper_update['real_agent'], 'credential_path_hits': credential_hits,
}
manifest_path = O / 'ACK5_V56_EVIDENCE_MANIFEST.json'
dump(manifest_path, manifest)
zip_path = O / 'ACK5_V56_EVIDENCE.zip'
if zip_path.exists():
    raise FileExistsError(zip_path)
with zipfile.ZipFile(zip_path, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
    for entry in entries:
        z.write(O.parent.parent.parent / Path(entry['source_path']).relative_to(R) if False else Path(entry['source_path']), entry['archive_path'])
    z.write(manifest_path, 'ACK5_V56_EVIDENCE_MANIFEST.json')
with zipfile.ZipFile(zip_path) as z:
    bad_crc = z.testzip()
    names = z.namelist()
    mismatches = []
    for entry in entries:
        data = z.read(entry['archive_path'])
        if len(data) != entry['bytes'] or hashlib.sha256(data).hexdigest() != entry['sha256']:
            mismatches.append(entry['archive_path'])
    manifest_bytes = z.read('ACK5_V56_EVIDENCE_MANIFEST.json')
    manifest_ok = hashlib.sha256(manifest_bytes).hexdigest() == sha(manifest_path)
    expected_names = {e['archive_path'] for e in entries} | {'ACK5_V56_EVIDENCE_MANIFEST.json'}
    exact_members = set(names) == expected_names and len(names) == len(expected_names)
verification = {
    'schema': 'ack5-v56-evidence-verification-v1', 'created_at': NOW,
    'status': 'passed' if bad_crc is None and not mismatches and manifest_ok and exact_members else 'failed',
    'zip': str(zip_path), 'zip_bytes': zip_path.stat().st_size, 'zip_sha256': sha(zip_path),
    'payload_files_rehashed': len(entries) - sum(m is not None for m in mismatches),
    'payload_files_expected': len(entries), 'manifest_sha256': sha(manifest_path), 'manifest_reread_ok': manifest_ok,
    'crc_failure': bad_crc, 'hash_mismatches': mismatches, 'exact_member_set': exact_members,
    'archive_members': len(names), 'real_gated_writes_added_by_packaging': 0,
}
dump(O / 'ACK5_V56_EVIDENCE_VERIFICATION.json', verification)
if verification['status'] != 'passed':
    raise RuntimeError('evidence ZIP verification failed')
print(json.dumps({'status': 'passed', 'version': 'v0.56', 'queue': counts,
                  'paper_update': str(O / 'formal01/PAPER_UPDATE.json'),
                  'evidence_zip': str(zip_path), 'zip_bytes': verification['zip_bytes'],
                  'zip_sha256': verification['zip_sha256'], 'payload_rehashed': f"{len(entries)}/{len(entries)}",
                  'verification': str(O / 'ACK5_V56_EVIDENCE_VERIFICATION.json')}, ensure_ascii=False, indent=2))
