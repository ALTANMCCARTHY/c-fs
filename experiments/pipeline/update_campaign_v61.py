#!/usr/bin/env python3
"""Advance campaign records after the audited v0.61 bibliography milestone."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone

PROJECT = Path(__file__).resolve().parents[2]
CAMPAIGN = PROJECT / "experiments/campaign"
HERE = PROJECT / "paper/submission/working_bibliography_v61"
NOW = datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


paper_hashes = {
    "cmu_pdf": "paper/main.pdf",
    "cmu_pdf_sha256": sha(PROJECT / "paper/main.pdf"),
    "cmu_pdf_pages": 88,
    "cmu_tex": "paper/main.tex",
    "cmu_tex_sha256": sha(PROJECT / "paper/main.tex"),
    "chinese": "论文初稿_零配合多Agent写时协调.md",
    "chinese_sha256": sha(PROJECT / "论文初稿_零配合多Agent写时协调.md"),
    "bibliography": "paper/references.bib",
    "bibliography_sha256": sha(PROJECT / "paper/references.bib"),
    "registry": "experiments/provenance/SOURCE_REGISTRY.json",
    "registry_sha256": sha(PROJECT / "experiments/provenance/SOURCE_REGISTRY.json"),
    "audit": "paper/audit_v61.json",
    "audit_sha256": sha(PROJECT / "paper/audit_v61.json"),
    "audit_checks": "46/46",
}
result_summary = (
    "CMU v0.61 bibliography/source-registry sync: 22 entries byte-equal to audited ISSTA BibTeX; "
    "11 entry blocks changed, five audited correctness fixes; independent sync 112/112, provenance tests 5/5; "
    "88-page PDF automated 19/19, direct visual 17/17, rerender 4/4, joint 46/46; "
    "56-member ZIP, 55/55 independent member checks; zero new gated writes, ACK5 unpromoted, real-Agent null"
)

heartbeat_path = CAMPAIGN / "heartbeat.json"
heartbeat = json.loads(heartbeat_path.read_text())
heartbeat["created_at"] = NOW
heartbeat["iteration"] = 101
heartbeat["active"] = []
heartbeat["status"] = "completed_bibliography_sync_v61_next_candidate_evidence_refresh"
heartbeat["current_work"] = {
    "id": "working-bibliography-registry-sync-v61",
    "status": "completed",
    "scope": "CMU bibliography, current source registry, Chinese references, PDF release and historical candidate evidence-gap synchronization",
    "result": result_summary,
    "paper": paper_hashes,
    "sync_audit": "paper/submission/working_bibliography_v61/INDEPENDENT_AUDIT.json",
    "sync_audit_checks": "112/112",
    "candidate_gap": "paper/submission/working_bibliography_v61/SUBMISSION_EVIDENCE_SYNC_V61.json",
    "zip": "CMU_V61_BIBLIOGRAPHY_SYNC_20261210.zip",
    "zip_sha256": sha(PROJECT / "CMU_V61_BIBLIOGRAPHY_SYNC_20261210.zip"),
    "zip_members": 56,
    "zip_reread": "55/55",
    "zip_reread_sha256": sha(HERE / "ZIP_REREAD.json"),
    "development_failures_preserved": [
        "bibliography-v61-sync-01.log",
        "bibliography-v61-independent-audit-01.log",
        "bibliography-v61-independent-audit-02.log",
        "paper-v61-finalize.log",
        "paper-v61-finalize-02.log",
    ],
    "new_gated_writes": 0,
    "ack5_promoted": False,
    "real_agent_results": None,
}
heartbeat["next_priority"] = "既有#26：不投稿、不覆盖历史包，刷新SAIS/ISSTA派生候选的v0.61证据栈并重跑对应验收；作者、COI、venue单选、artifact路由、费用和go/no-go保持外部开放；不自动启动新写入矩阵"
heartbeat["queue_counts"] = {"completed": 87, "pending": 1, "in_progress": 0}
heartbeat["paper_refs"] = [
    "paper/main.tex", "paper/main.pdf", "论文初稿_零配合多Agent写时协调.md",
    "paper/main_v60.tex", "paper/main_v60.pdf", "experiments/results/chinese_draft_v60.md",
    "paper/main_v61.tex", "paper/main_v61.pdf", "paper/references_v61.bib", "experiments/results/chinese_draft_v61.md",
    "paper/audit_v61.json", "paper/submission/working_bibliography_v61/SUBMISSION_EVIDENCE_SYNC_V61.md",
]
assert heartbeat["real_agent_execution"]["execution_ready"] is False
assert all(value is None for key, value in heartbeat["real_agent_execution"].items() if key != "execution_ready")
write_json(heartbeat_path, heartbeat)

recovery_path = CAMPAIGN / "recovery.json"
recovery = json.loads(recovery_path.read_text())
recovery["updated_at"] = NOW
recovery["task"] = "working-bibliography-registry-sync-v61"
recovery["status"] = "completed_bibliography_sync_v61_next_candidate_evidence_refresh"
recovery["queue"] = {"completed": 87, "pending": 1, "in_progress": 0}
history_line = f"{NOW} v0.61书目与来源总账同步完成：22条逐字节一致，112/112独立审计、5/5总账测试、46/46联合审计；88页，56成员ZIP 55/55；候选需派生刷新，真实Agent=null"
if not any("v0.61书目与来源总账同步完成" in row for row in recovery["history"]):
    recovery["history"].append(history_line)
recovery["process_recovery"] = {
    "unexpected_experiment_processes": 0,
    "defunct_processes": 0,
    "checked_at": NOW,
    "action": "no experimental process to resume; bibliography synchronization, PDF build, visual review, release audit and ZIP reread complete",
}
recovery["last_completed_task"] = "working-bibliography-registry-sync-v61"
recovery["last_progress_task"] = "working-bibliography-registry-sync-v61"
recovery["next_task"] = heartbeat["next_priority"]
recovery["papers"] = paper_hashes
recovery["bibliography_v61"] = {
    "status": "completed_not_submission_ready",
    "canonical_entries": 22,
    "canonical_field_audit": "196/196",
    "canonical_offline_audit": "25/25",
    "changed_entry_blocks": 11,
    "independent_sync_audit": "112/112",
    "provenance_tests": "5/5",
    "pdf_automated": "19/19",
    "direct_visual": "17/17",
    "rerender": "4/4",
    "joint_release": "46/46",
    "zip": "CMU_V61_BIBLIOGRAPHY_SYNC_20261210.zip",
    "zip_sha256": sha(PROJECT / "CMU_V61_BIBLIOGRAPHY_SYNC_20261210.zip"),
    "zip_members": 56,
    "zip_reread": "55/55",
    "historical_candidates_require_derived_refresh": True,
    "frozen_candidates_modified": False,
    "frozen_experiments_rerun": False,
    "new_gated_writes": 0,
    "ack5_promoted": False,
    "real_agent_results": None,
    "submission_ready": False,
}
write_json(recovery_path, recovery)

queue_path = CAMPAIGN / "queue.json"
queue = json.loads(queue_path.read_text())
assert not any(task["id"] == "working-bibliography-registry-sync-v61" for task in queue["tasks"])
queue["tasks"].append({
    "id": "working-bibliography-registry-sync-v61",
    "kind": "bibliography_and_submission_evidence",
    "created_at": NOW,
    "started_at": "2026-12-10T10:34:00+08:00",
    "completed_at": NOW,
    "attempts": 1,
    "status": "completed",
    "summary": result_summary,
    "paper_sha256": paper_hashes["cmu_pdf_sha256"],
    "zip_sha256": sha(PROJECT / "CMU_V61_BIBLIOGRAPHY_SYNC_20261210.zip"),
    "real_agent_results": None,
})
for task in queue["tasks"]:
    if task["id"] == "conference-submission-evidence-and-venue":
        task["attempts"] = 4
        task["last_resumed_at"] = NOW
        task["last_progress_at"] = NOW
        task["current_work"] = "v0.61 bibliography and current source registry synchronized; historical SAIS/ISSTA candidates explicitly require fresh derived evidence refresh before author review; neither candidate nor ZIP was modified."
        task["result"] = result_summary
queue["updated_at"] = NOW
queue["counts"] = {"completed": 87, "pending": 1}
queue["queue_counts"] = {"completed": 87, "pending": 1}
assert sum(task["status"] == "completed" for task in queue["tasks"]) == 87
assert sum(task["status"] == "pending" for task in queue["tasks"]) == 1
write_json(queue_path, queue)

research_entry = f"""
## 2026-12-10 v0.61 书目与来源总账同步完成（{NOW}）

- 接续既有#26，不重跑冻结矩阵。CMU 22条BibTeX与经196/196字段审计、25/25离线审计的ISSTA书目逐字节一致；11个条目块更新，五项既定正确性勘误进入当前工作论文和来源总账。同步审计112/112，来源总账磁盘测试5/5。
- v0.61英中稿与88页PDF完成；自动19/19、直接视觉17/17、独立复渲染4/4、联合46/46。PDF=`{paper_hashes['cmu_pdf_sha256']}`，TeX=`{paper_hashes['cmu_tex_sha256']}`，中文=`{paper_hashes['chinese_sha256']}`，书目=`{paper_hashes['bibliography_sha256']}`，registry=`{paper_hashes['registry_sha256']}`。
- 证据ZIP `CMU_V61_BIBLIOGRAPHY_SYNC_20261210.zip` 为56成员、{ (PROJECT / 'CMU_V61_BIBLIOGRAPHY_SYNC_20261210.zip').stat().st_size } bytes，SHA-256=`{sha(PROJECT / 'CMU_V61_BIBLIOGRAPHY_SYNC_20261210.zip')}`，独立逐成员55/55。
- 首轮同步reason断言、两次独立解析和两次历史ZIP文件名失败均留痕；只修正断言、解析与定位符，科学数据和冻结候选未改。两个历史候选明确要求后续派生刷新；未投稿、未晋升ACK5、零新增门禁写入，真实Agent=null。
"""
research_path = CAMPAIGN / "research_log.md"
research = research_path.read_text()
if "v0.61 书目与来源总账同步完成" not in research:
    research_path.write_text(research.rstrip() + "\n" + research_entry, encoding="utf-8")

daily_entry = f"""
## v0.61 书目与来源总账同步（{NOW}）

- 22条书目与已审计ISSTA版本逐字节一致；112/112同步审计、5/5来源测试，88页论文19/19自动、17/17视觉、4/4复渲染、46/46联合审计。
- 56成员证据ZIP独立重读55/55，SHA-256=`{sha(PROJECT / 'CMU_V61_BIBLIOGRAPHY_SYNC_20261210.zip')}`。
- 历史SAIS/ISSTA候选未改，但已明确标记需派生证据刷新；真实Agent=null，ACK5未晋升。
"""
daily_path = CAMPAIGN / "daily/2026-12-10.md"
daily = daily_path.read_text()
if "v0.61 书目与来源总账同步（" not in daily:
    daily_path.write_text(daily.rstrip() + "\n" + daily_entry, encoding="utf-8")

receipt = {
    "schema": "campaign-v61-bibliography-sync-receipt",
    "created_at": NOW,
    "iteration": 101,
    "status": "completed_bibliography_sync_v61_next_candidate_evidence_refresh",
    "queue_counts": {"completed": 87, "pending": 1, "in_progress": 0},
    "papers": paper_hashes,
    "zip_sha256": sha(PROJECT / "CMU_V61_BIBLIOGRAPHY_SYNC_20261210.zip"),
    "zip_reread_sha256": sha(HERE / "ZIP_REREAD.json"),
    "author_handoff_sha256": sha(PROJECT / "paper/submission/AUTHOR_HANDOFF.md"),
    "real_agent_results": None,
    "submission_ready": False,
}
write_json(CAMPAIGN / "v61_bibliography_sync_receipt.json", receipt)
print(json.dumps(receipt, ensure_ascii=False, indent=2))
