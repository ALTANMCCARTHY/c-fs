#!/usr/bin/env python3
"""Start the derived SAIS/ISSTA evidence-refresh milestone without rerunning experiments."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
CAMPAIGN = PROJECT / "experiments/campaign"
NOW = datetime.now(timezone(timedelta(hours=8))).isoformat()
TASK_ID = "derived-candidate-evidence-refresh-v61"
EXPECTED = {
    "paper/main.pdf": "7b19db1b5c3114df6f39c460d7bdef0164ad8abcfff72626ce1a0240336a928c",
    "paper/main.tex": "f8bada8b7551ceb4183afd4a872eb8fe912c7ac21d3691b1e1f5d92d4bc1ea16",
    "论文初稿_零配合多Agent写时协调.md": "ce1aaab82fd15de21226047eaf4b03c2b56e7a67f9ed62886bcc4ccd67584148",
    "paper/references.bib": "91ac5798208e4c127db1bb2b87d0e300546a521fde01389acb6194091b36941f",
    "SAIS2027_匿名复现包_candidate.zip": "41b14a805995f1a34593de4d5296aeaf54eafbff6ae4c52bd15bc81763c7b7ef",
    "ISSTA2027_匿名复现包_candidate.zip": "aa57a326e58bc97d56a70a9317380d2d5e1edb78f14724dcb93bc87adce41ff8",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


for relative, expected in EXPECTED.items():
    actual = sha(PROJECT / relative)
    assert actual == expected, (relative, actual, expected)

heartbeat_path = CAMPAIGN / "heartbeat.json"
heartbeat = json.loads(heartbeat_path.read_text(encoding="utf-8"))
assert heartbeat["iteration"] == 101
assert heartbeat["active"] == []
heartbeat.update({
    "created_at": NOW,
    "updated_at": NOW,
    "last_tick": NOW,
    "iteration": 102,
    "status": "running_derived_candidate_evidence_refresh_v61",
    "active": [TASK_ID],
    "next_priority": "完成#51：从v0.61派生SAIS/ISSTA新候选与证据包，独立验收；历史候选不改， venue与作者门槛保持开放",
    "queue_counts": {"completed": 87, "pending": 1, "in_progress": 1},
    "current_work": {
        "id": TASK_ID,
        "status": "running",
        "started_at": NOW,
        "source_paper": "CMU v0.61",
        "source_paper_sha256": EXPECTED["paper/main.pdf"],
        "scope": "fresh derived anonymous SAIS/ISSTA candidates, evidence-coverage ledger, refreshed source/raw/audit packages and route-specific local validation",
        "historical_candidates_modified": False,
        "new_gated_writes": 0,
        "ack5_promoted": False,
        "real_agent_results": None,
        "submission_ready": False,
    },
})
assert heartbeat["real_agent_execution"]["execution_ready"] is False
assert all(value is None for key, value in heartbeat["real_agent_execution"].items() if key != "execution_ready")
write_json(heartbeat_path, heartbeat)

queue_path = CAMPAIGN / "queue.json"
queue = json.loads(queue_path.read_text(encoding="utf-8"))
assert not any(task["id"] == TASK_ID for task in queue["tasks"])
queue["tasks"].append({
    "id": TASK_ID,
    "kind": "submission_evidence_refresh",
    "priority": 61,
    "status": "in_progress",
    "attempts": 1,
    "created_at": NOW,
    "started_at": NOW,
    "depends_on": ["working-bibliography-registry-sync-v61"],
    "expected_outputs": [
        "paper/submission/derived_v61/sais27/main.pdf",
        "paper/submission/derived_v61/issta27/main.pdf",
        "paper/submission/derived_v61/EVIDENCE_COVERAGE.json",
        "SAIS2027_匿名复现包_derived_v61.zip",
        "ISSTA2027_匿名复现包_derived_v61.zip",
    ],
    "summary": "从CMU v0.61派生双venue匿名候选与证据包；不覆盖历史候选、不投稿、不重跑冻结实验",
    "real_agent_results": None,
})
for task in queue["tasks"]:
    if task["id"] == "conference-submission-evidence-and-venue":
        task["last_resumed_at"] = NOW
        task["last_progress_at"] = NOW
        task["current_work"] = "Native #51 is refreshing derived SAIS/ISSTA candidates and evidence packages from CMU v0.61; historical candidates remain frozen."
queue["updated_at"] = NOW
queue["counts"] = {"completed": 87, "pending": 1, "in_progress": 1}
queue["queue_counts"] = dict(queue["counts"])
assert sum(task["status"] == "completed" for task in queue["tasks"]) == 87
assert sum(task["status"] == "pending" for task in queue["tasks"]) == 1
assert sum(task["status"] == "in_progress" for task in queue["tasks"]) == 1
write_json(queue_path, queue)

recovery_path = CAMPAIGN / "recovery.json"
recovery = json.loads(recovery_path.read_text(encoding="utf-8"))
recovery.update({
    "updated_at": NOW,
    "task": TASK_ID,
    "status": "running_derived_candidate_evidence_refresh_v61",
    "queue": {"completed": 87, "pending": 1, "in_progress": 1},
    "active": [TASK_ID],
    "last_progress_task": TASK_ID,
    "next_task": heartbeat["next_priority"],
    "process_recovery": {
        "unexpected_experiment_processes": 0,
        "defunct_processes": 0,
        "checked_at": NOW,
        "action": "no experimental process to resume; start document/package-only derived candidate refresh",
    },
})
recovery["history"].append(f"{NOW} 启动#51：从CMU v0.61派生SAIS/ISSTA候选与证据包；历史PDF/ZIP不改，零新增门禁写入，真实Agent=null")
write_json(recovery_path, recovery)

entry = f"""
## 2026-12-10 #51 派生候选证据刷新启动（{NOW}）

- 每次触发接续检查完成：heartbeat/recovery/queue、v0.60实验日志、v0.61英中稿和构建产物一致；没有意外实验、编译、打包或僵尸进程需要恢复。
- 固定v0.61 PDF/TeX/中文/书目和两个历史候选ZIP哈希；启动#51，从当前工作论文派生新的SAIS/ISSTA匿名候选、证据覆盖总账和独立ZIP，不覆盖历史文件。
- 本轮只做文档、证据整理与离线验收，不启动新写入矩阵；ACK5不晋升，真实Agent全部指标保持null，作者、venue单选、artifact路由、费用和go/no-go保持开放。
"""
research_path = CAMPAIGN / "research_log.md"
research_path.write_text(research_path.read_text(encoding="utf-8").rstrip() + "\n" + entry, encoding="utf-8")

daily_path = CAMPAIGN / "daily/2026-12-10.md"
daily_path.write_text(daily_path.read_text(encoding="utf-8").rstrip() + "\n" + entry, encoding="utf-8")

receipt = {
    "schema": "campaign-derived-candidate-refresh-start-v61",
    "created_at": NOW,
    "iteration": 102,
    "task": TASK_ID,
    "status": "running",
    "verified_hashes": EXPECTED,
    "queue_counts": heartbeat["queue_counts"],
    "new_gated_writes": 0,
    "real_agent_results": None,
    "submission_ready": False,
}
write_json(CAMPAIGN / "v61_candidate_refresh_start_receipt.json", receipt)
print(json.dumps(receipt, ensure_ascii=False, indent=2))
