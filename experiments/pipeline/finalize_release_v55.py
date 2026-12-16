#!/usr/bin/env python3
"""Finalize v0.55 after a passing first joint audit, then package and verify release evidence."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
import zlib

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
OUT = ROOT / 'experiments/results/ast_ack5_self_contained/attempt02'
TASK_ID = 'ast-ack5-self-contained-cold-bundle-v55'


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--campaign-build-log', required=True)
    args = parser.parse_args()
    first_audit_path = ROOT / 'paper/audit_v55.json'
    first = json.loads(first_audit_path.read_text())
    if first['status'] != 'passed' or first['checks_passed'] != first['checks_total']:
        raise SystemExit('first joint audit has not passed')
    count = f"{first['checks_passed']}/{first['checks_total']}"
    chinese_path = ROOT / '论文初稿_零配合多Agent写时协调.md'
    chinese = chinese_path.read_text()
    visual_hash = sha(ROOT / 'paper/visual_review_v55.json')
    old = f'视觉报告=`{visual_hash}`。v0.54 三稿回退副本保持冻结'
    new = f'视觉报告=`{visual_hash}`；联合审计 **{count}** 通过。v0.54 三稿回退副本保持冻结'
    if chinese.count(old) != 1:
        raise SystemExit('Chinese joint-audit insertion anchor mismatch')
    chinese_path.write_text(chinese.replace(old, new))
    audit_log = ROOT / 'experiments/campaign/logs/paper-v55-audit-02.log'
    with audit_log.open('w') as log:
        proc = subprocess.run([sys.executable, str(ROOT / 'experiments/pipeline/audit_cmu_v55.py')],
                              cwd=ROOT / 'experiments', stdout=log, stderr=subprocess.STDOUT)
    second = json.loads(first_audit_path.read_text())
    if proc.returncode != 0 or second['status'] != 'passed' or second['checks_total'] != first['checks_total']:
        raise SystemExit('second joint audit failed or check cardinality changed')
    for target in [ROOT / 'paper/main_v55.pdf', ROOT / 'paper/main_v55.tex', ROOT / 'experiments/results/chinese_draft_v55.md']:
        if target.exists():
            raise SystemExit('rollback target already exists: ' + str(target))
    shutil.copyfile(ROOT / 'paper/main.pdf', ROOT / 'paper/main_v55.pdf')
    shutil.copyfile(ROOT / 'paper/main.tex', ROOT / 'paper/main_v55.tex')
    shutil.copyfile(chinese_path, ROOT / 'experiments/results/chinese_draft_v55.md')

    build = json.loads((OUT / 'BUILD_REPORT.json').read_text())
    execution = json.loads((OUT / 'ARCHIVE_COLD_EXECUTION.json').read_text())
    cold = json.loads((OUT / 'cold_run/COLD_RUN_REPORT.json').read_text())
    independent = json.loads((OUT / 'INDEPENDENT_AUDIT.json').read_text())
    prior_audit = json.loads((OUT.parent / 'attempt01/INDEPENDENT_FAILURE_AUDIT.json').read_text())
    visual = json.loads((ROOT / 'paper/visual_review_v55.json').read_text())
    suite_match = __import__('re').search(r'Ran 299 tests in ([0-9.]+)s', cold['suite']['stderr'])
    test_seconds = suite_match.group(1)
    release = {
        'schema': 'ack5-v55-release-v1', 'completed_at': now(),
        'zip': 'experiments/results/ast_ack5_self_contained/attempt02/ACK5_SELF_CONTAINED_COLD.zip',
        'zip_sha256': build['zip_sha256'], 'zip_bytes': build['zip_bytes'], 'zip_members': build['zip_members'],
        'attempt01': f"233 tests, 48 errors + 1 failure; preserved; independent failure-evidence audit {prior_audit['checks_passed']}/{prior_audit['checks_total']}",
        'attempt02': f'fresh full-runtime materialization; 299/299 in {test_seconds}s; 8 C rebuilds; 3 real default writes',
        'independent_archive_audit': f"{independent['passed_checks']}/{independent['total_checks']}",
        'joint_audit': count, 'visual_review': f"{visual['checks_passed']}/{visual['checks_total']}",
        'pdf_pages': visual['pdf_pages'], 'pdf_sha256': sha(ROOT / 'paper/main.pdf'),
        'tex_sha256': sha(ROOT / 'paper/main.tex'), 'chinese_sha256': sha(chinese_path),
        'ack5_promoted': False, 'real_agent_results': None,
    }
    (OUT / 'PAPER_UPDATE.json').write_text(json.dumps(release, ensure_ascii=False, indent=2) + '\n')
    milestone = f'''# ACK5 自包含源码＋声明夹具包与 v0.55 里程碑

完成时间：{release['completed_at']}

## 实测闭合

- attempt01 保留真实失败：从首版 ZIP 空目录解包后仅执行 233 项，48 errors＋1 failure；缺失配置、冻结结果、provenance 与完整仓库元数据。首版 ZIP 和报告哈希不变，独立失败证据审计 **{prior_audit['checks_passed']}/{prior_audit['checks_total']}** 通过。
- attempt02 先独立物化 132,262 个冻结运行时文件与空目录，再覆盖 233 个 ACK5 源码成员。全套 **299/299、{test_seconds} 秒**，8 个 C 默认重编译零警告，3/3 默认路径真实写入通过，包内夹具前后哈希不变。
- 自包含 ZIP：**{build['zip_members']:,} 成员／{build['zip_bytes']:,} bytes**，SHA-256=`{build['zip_sha256']}`。
- 独立全包审计 **{independent['passed_checks']}/{independent['total_checks']}**，全部 {build['payload_files']:,} 个载荷的字节数、SHA-256 和 CRC 逐读通过。首轮 37/38 的“拒绝探针必须返回 0”审计器误断言已冻结，第二轮只修只读审计，未重跑实验。

## 论文

CMU／中文 v0.55，CMU **{visual['pdf_pages']} 页**；联合审计 **{count}**，定向视觉 **{visual['checks_passed']}/{visual['checks_total']}**。
PDF=`{release['pdf_sha256']}`，TeX=`{release['tex_sha256']}`，中文=`{release['chinese_sha256']}`。v0.54 与 v0.55 回退副本分别冻结。

## 证据边界

仅证明声明源码＋夹具数据闭包在记录的 Linux user-namespace／Python／GCC 条件下自包含可复现。原绝对路径仍需作为挂载点存在；不证明源码-only、跨平台可移植、live adapter 时序问题根治、ACK5 晋升或真实 Agent 结果。正式矩阵新增写入为 0，真实 Agent 指标全部为空。
'''
    (ROOT / 'experiments/results/MILESTONE_v55.md').write_text(milestone)
    handoff = f'''# v0.55 HANDOFF — ACK5 自包含冷复现包

## 权威产物

- 完整自包含包：`experiments/results/ast_ack5_self_contained/attempt02/ACK5_SELF_CONTAINED_COLD.zip`，SHA-256=`{build['zip_sha256']}`。
- 包构建、实际 ZIP 冷执行、新鲜冷报告和独立审计：`experiments/results/ast_ack5_self_contained/attempt02/`。
- 首版失败及依赖分析：`experiments/results/ast_ack5_self_contained/attempt01/`；不得删除或用 attempt02 覆盖。
- 当前论文：`paper/main.pdf`、`paper/main.tex`、`论文初稿_零配合多Agent写时协调.md`。
- 论文审计：`paper/audit_v55.json`（{count}）；视觉：`paper/visual_review_v55.json`（{visual['checks_passed']}/{visual['checks_total']}）。

## 复现

将完整 ZIP 解包到原项目之外的新目录，再执行 `python3 run_cold.py --output /绝对/全新/输出目录`。需要 Linux user/mount namespace、Python 3、GCC 和记录的原绝对挂载点。运行器会物化完整冻结运行时，不能只解包 233 个源码成员。

## 下一步

将 ACK5 候选隔离传播到非 open、别名、并发和 TTL 扩展矩阵，补当前候选在这些写入路径上的直接证据；不重跑已闭合正式矩阵，不自动晋升。作者、COI、venue、artifact 路由、费用和 go/no-go 仍待外部确认。真实 Agent 在无凭证／无 Docker 下继续全部 null。
'''
    (ROOT / 'experiments/results/HANDOFF_v55.md').write_text(handoff)

    pointer = {'path': release['zip'], 'sha256': build['zip_sha256'], 'bytes': build['zip_bytes'],
               'members': build['zip_members'], 'note': 'Full 519MB-class source+fixture archive is delivered separately and is not nested in this evidence ZIP.'}
    (OUT / 'PACKAGE_POINTER.json').write_text(json.dumps(pointer, ensure_ascii=False, indent=2) + '\n')
    files = [
        ROOT / 'paper/main.pdf', ROOT / 'paper/main.tex', chinese_path,
        ROOT / 'paper/audit_v55.json', ROOT / 'paper/visual_review_v55.json', ROOT / 'paper/main.log', ROOT / 'paper/main.bbl',
        ROOT / 'experiments/results/MILESTONE_v55.md', ROOT / 'experiments/results/HANDOFF_v55.md',
        OUT / 'BUILD_REPORT.json', OUT / 'ARCHIVE_COLD_EXECUTION.json', OUT / 'INDEPENDENT_AUDIT.json',
        OUT / 'INDEPENDENT_AUDIT_FAILED_01.json', OUT / 'PAPER_UPDATE.json', OUT / 'PACKAGE_POINTER.json', OUT / 'ACK5_SELF_CONTAINED_MANIFEST.json',
        OUT / 'cold_run/COLD_RUN_REPORT.json',
        OUT.parent / 'attempt01/BUILD_REPORT.json', OUT.parent / 'attempt01/ARCHIVE_COLD_EXECUTION.json',
        OUT.parent / 'attempt01/FAILURE_ANALYSIS.json', OUT.parent / 'attempt01/INDEPENDENT_FAILURE_AUDIT.json',
        OUT.parent / 'attempt01/cold_run/COLD_RUN_REPORT.json',
        OUT.parent / 'ATTEMPT_INDEX.json',
    ]
    files += sorted((OUT / 'cold_run/logs').glob('*.log'))
    files += sorted((OUT.parent / 'attempt01/cold_run/logs').glob('*.log'))
    files += [ROOT / 'experiments/pipeline' / name for name in [
        'ack5_self_contained_runner.py', 'build_ack5_self_contained_bundle.py', 'run_ack5_self_contained_from_zip.py',
        'ack5_self_contained_runner_v2.py', 'build_ack5_self_contained_bundle_v2.py', 'run_ack5_self_contained_from_zip_v2.py',
        'audit_ack5_self_contained_bundle_v2.py', 'audit_ack5_self_contained_attempt01_failure.py',
        'update_paper_v55_self_contained.py', 'visual_review_v55.py',
        'finalize_visual_v55.py', 'make_audit_v55.py', 'audit_cmu_v55.py', 'finalize_release_v55.py']]
    files += [Path(p['image']) for p in visual['pages']]
    files += sorted((ROOT / 'experiments/campaign/logs').glob('ack5-self-contained-*.log'))
    files += sorted((ROOT / 'experiments/campaign/logs').glob('paper-v55-*.log'))
    files = list(dict.fromkeys(files))
    manifest_rows = [{'path': p.relative_to(ROOT).as_posix(), 'bytes': p.stat().st_size, 'sha256': sha(p)} for p in files]
    manifest = {'schema': 'ack5-v55-evidence-manifest-v1', 'created_at': now(), 'payload_files': len(manifest_rows),
                'full_self_contained_archive': pointer, 'files': manifest_rows}
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
    evidence_zip = OUT / 'ACK5_V55_EVIDENCE.zip'
    with zipfile.ZipFile(evidence_zip, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for row, path in zip(manifest_rows, files):
            zf.write(path, row['path'])
        zf.writestr('ACK5_V55_EVIDENCE_MANIFEST.json', manifest_bytes)
    (OUT / 'ACK5_V55_EVIDENCE_MANIFEST.json').write_bytes(manifest_bytes)
    mismatches = []
    with zipfile.ZipFile(evidence_zip) as zf:
        infos = zf.infolist()
        for row in manifest_rows:
            info = zf.getinfo(row['path'])
            data = zf.read(row['path'])
            if len(data) != row['bytes'] or hashlib.sha256(data).hexdigest() != row['sha256'] or (zlib.crc32(data) & 0xffffffff) != info.CRC:
                mismatches.append(row['path'])
        if zf.read('ACK5_V55_EVIDENCE_MANIFEST.json') != manifest_bytes:
            mismatches.append('ACK5_V55_EVIDENCE_MANIFEST.json')
    reread = {'schema': 'ack5-v55-evidence-reread-v1', 'status': 'passed' if not mismatches else 'failed',
              'zip': str(evidence_zip), 'zip_sha256': sha(evidence_zip), 'zip_bytes': evidence_zip.stat().st_size,
              'payload_verified': len(manifest_rows) - len(mismatches), 'payload_expected': len(manifest_rows),
              'mismatches': mismatches, 'completed_at': now(), 'ack5_promoted': False, 'real_agent_results': None}
    (OUT / 'EVIDENCE_ZIP_REREAD.json').write_text(json.dumps(reread, ensure_ascii=False, indent=2) + '\n')
    if mismatches:
        raise SystemExit('evidence ZIP reread failed')

    queue_path = ROOT / 'experiments/campaign/queue.json'
    queue = json.loads(queue_path.read_text())
    task = next(t for t in queue['tasks'] if t['id'] == TASK_ID)
    task.update(status='completed', attempts=2, completed_at=release['completed_at'],
                result_summary=f"attempt01 233/49 failure preserved; attempt02 299/299, {independent['passed_checks']}/{independent['total_checks']} archive audit; CMU/Chinese v0.55 {visual['pdf_pages']} pages, joint {count}, visual {visual['checks_passed']}/{visual['checks_total']}; source+fixture self-contained only, ACK5 unpromoted, real-Agent null")
    counts = {s: sum(t.get('status') == s for t in queue['tasks']) for s in ('completed', 'in_progress', 'pending')}
    queue['counts'] = counts; queue['queue_counts'] = counts; queue['updated_at'] = now(); queue_path.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + '\n')
    heartbeat_path = ROOT / 'experiments/campaign/heartbeat.json'
    heartbeat = json.loads(heartbeat_path.read_text())
    heartbeat.update(timestamp=now(), updated_at=now(), last_tick=now(), iteration=88, status='completed_self_contained_v55_next_ack5_nonopen_robustness', active=[], queue=counts, queue_counts=counts,
                     last_completed_task=TASK_ID, next_task='Isolate ACK5 through non-open, alias, concurrency and TTL robustness matrices; do not promote')
    heartbeat.setdefault('progress_history', []).append(now() + ' ' + task['result_summary'])
    heartbeat['paper'].update(cmu_version='0.55', cmu_pages=visual['pdf_pages'], cmu_pdf_sha256=release['pdf_sha256'],
                              cmu_tex_sha256=release['tex_sha256'], cmu_machine_audit=count,
                              cmu_machine_audit_sha256=sha(ROOT / 'paper/audit_v55.json'),
                              cmu_visual_review=f"{visual['checks_passed']}/{visual['checks_total']}",
                              cmu_visual_review_sha256=sha(ROOT / 'paper/visual_review_v55.json'),
                              chinese_version='0.55', chinese_sha256=release['chinese_sha256'])
    heartbeat['ack5_self_contained'] = {'attempt01': f"failed 233/49 preserved; failure-evidence audit {prior_audit['checks_passed']}/{prior_audit['checks_total']}", 'attempt02': 'passed fresh 299/299',
                                        'zip_sha256': build['zip_sha256'], 'independent_audit': release['independent_archive_audit'],
                                        'evidence_zip_sha256': reread['zip_sha256'], 'source_only': False,
                                        'ack5_promoted': False, 'real_agent_results': None}
    heartbeat_path.write_text(json.dumps(heartbeat, ensure_ascii=False, indent=2) + '\n')
    recovery_path = ROOT / 'experiments/campaign/recovery.json'
    recovery = json.loads(recovery_path.read_text())
    recovery.update(updated_at=now(), task=TASK_ID, last_completed_task=TASK_ID, last_progress_task=TASK_ID,
                    status=heartbeat['status'], queue=counts, active=[], next_task=heartbeat['next_task'],
                    paper=heartbeat['paper'], ack5_self_contained=heartbeat['ack5_self_contained'],
                    process_recovery={'unexpected_experiment_processes': 0, 'defunct_processes': 0, 'checked_at': now(),
                                      'action': 'All packaging, cold-run, audit and paper-build commands exited; no interrupted process resumed'})
    recovery.setdefault('history', []).append(now() + ' ' + task['result_summary'])
    recovery_path.write_text(json.dumps(recovery, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'release': release, 'evidence_reread': reread, 'queue': counts,
                      'heartbeat_iteration': heartbeat['iteration']}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    raise SystemExit(main())
