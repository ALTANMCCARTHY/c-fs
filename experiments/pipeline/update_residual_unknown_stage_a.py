#!/usr/bin/env python3
"""Record ACK5 residual-unknown Stage A without closing Stage B."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
CAMPAIGN = PROJECT / "experiments/campaign"
OUT = PROJECT / "experiments/results/ast_ack5_residual_unknown"
TASK = "ast-ack5-residual-unknown-audit-v62"
NOW = datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


receipt_path = OUT / "STAGE_A_RECEIPT.json"
receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
raw = json.loads((OUT / "raw_audit.json").read_text(encoding="utf-8"))
independent = json.loads((OUT / "INDEPENDENT_RAW_AUDIT.json").read_text(encoding="utf-8"))
assert receipt["status"] == "stage_a_complete_stage_b_not_executed"
assert receipt["runtime_witnesses_executed"] is False
assert receipt["new_gated_writes"] == 0
assert raw["status"] == "passed" and raw["checks_passed"] == raw["checks_total"] == 17
assert independent["status"] == "passed" and independent["checks_passed"] == independent["checks_total"] == 36
assert raw["by_arm"]["ack5"] == {"records": 60, "admit": 36, "deny": 24}

queue_path = CAMPAIGN / "queue.json"
queue = json.loads(queue_path.read_text(encoding="utf-8"))
task = next(task for task in queue["tasks"] if task["id"] == TASK)
assert task["status"] == "in_progress"
task.update({
    "last_progress_at": NOW,
    "stage_a": "completed:180 unknown rows;ACK3 60/0,ACK4 36/24,ACK5 36/24 admit/deny;17/17 and independent36/36;zero new writes;unknown remains unscored",
    "stage_a_receipt": "experiments/results/ast_ack5_residual_unknown/STAGE_A_RECEIPT.json",
    "stage_a_receipt_sha256": sha(receipt_path),
    "stage_b": "not_executed; concrete runtime witness preregistration required",
    "current_work": "Freeze Stage B concrete runtime bindings and witness predictions before execution",
})
queue["updated_at"] = NOW
write_json(queue_path, queue)

heartbeat_path = CAMPAIGN / "heartbeat.json"
heartbeat = json.loads(heartbeat_path.read_text(encoding="utf-8"))
assert heartbeat["iteration"] == 103 and heartbeat["active"] == [TASK]
heartbeat.update({
    "updated_at": NOW,
    "last_tick": NOW,
    "iteration": 104,
    "status": "running_ack5_residual_unknown_stage_b_preregistration",
    "last_supplementary": "ack5-residual-unknown-stage-a-raw-audit-closed",
    "supplementary_checkpoint": "180条unknown只读分账：ACK3=60/0、ACK4=36/24、ACK5=36/24 admit/deny；17/17+36/36；false占位不等于安全，Stage B未执行",
    "next_priority": "为#52 Stage B冻结具体runtime环境、语义oracle和逐案例预言，独立审计后才执行witness；不得把具体环境结果外推",
    "current_work": {
        "id": TASK,
        "status": "stage_a_complete_stage_b_preregistration_next",
        "started_at": task["started_at"],
        "last_progress_at": NOW,
        "stage_a_receipt_sha256": sha(receipt_path),
        "raw_audit_sha256": sha(OUT / "raw_audit.json"),
        "independent_audit_sha256": sha(OUT / "INDEPENDENT_RAW_AUDIT.json"),
        "new_gated_writes": 0,
        "runtime_witnesses_executed": False,
        "ack5_promoted": False,
        "real_agent_results": None,
    },
    "residual_unknown_stage_a": {
        "completed_at": NOW,
        "formal_raw_sha256": receipt["formal_raw_sha256"],
        "unknown_rows": 180,
        "ack3_admit_deny": "60/0",
        "ack4_admit_deny": "36/24",
        "ack5_admit_deny": "36/24",
        "internal_audit": "17/17",
        "independent_audit": "36/36",
        "placeholder_rule": "missed/false=false are placeholders;semantic_scored=false excludes all unknown rows;no safety reclassification",
        "new_gated_writes": 0,
        "real_agent_results": None,
    },
})
assert heartbeat["paper"]["cmu_version"] == "0.61"
assert heartbeat["real_agent_execution"]["execution_ready"] is False
assert all(value is None for key, value in heartbeat["real_agent_execution"].items() if key != "execution_ready")
write_json(heartbeat_path, heartbeat)

recovery_path = CAMPAIGN / "recovery.json"
recovery = json.loads(recovery_path.read_text(encoding="utf-8"))
recovery.update({
    "updated_at": NOW,
    "status": "running_ack5_residual_unknown_stage_b_preregistration",
    "last_progress_task": TASK,
    "next_task": heartbeat["next_priority"],
    "residual_unknown_stage_a": heartbeat["residual_unknown_stage_a"],
})
recovery["history"].append(f"{NOW} #52 Stage A闭合：180条unknown只读分账17/17+36/36；ACK5=36 admit/24 deny但未计分，Stage B尚未执行，真实Agent=null")
write_json(recovery_path, recovery)

entry = f"""
## #52 Stage A residual-unknown 冻结 raw 分账（{NOW}）

- 实际重读1800条正式raw，其中unknown 180条、三臂各60条；ACK3为60/0，ACK4与ACK5均为36/24 admit/deny。ACK5三个案例各12/12 admit、两个案例各12/12 deny，详见raw_audit.md。
- 关键口径修正：unknown行的missed/false字段是false占位，排除依赖semantic_scored=false，final_matches_ideal=null；这些0不是安全证据，36/24也不是漏拒/误拒。
- 第一次null类型假设、第二次15/17占位假设失败均留痕；最终17/17，独立实现36/36。新增gated writes=0，Stage B runtime witness未执行，稳定默认和ACK5未改。
- 下一步先冻结具体runtime绑定、语义oracle和逐案例预言再执行witness；v0.61论文与派生候选保持当前锚点，真实Agent=null。
"""
for path in (CAMPAIGN / "research_log.md", CAMPAIGN / "daily/2026-12-10.md"):
    path.write_text(path.read_text(encoding="utf-8").rstrip() + "\n" + entry, encoding="utf-8")
print(json.dumps({"updated_at": NOW, "iteration": heartbeat["iteration"], "task": TASK, "stage_a": receipt["status"], "queue_counts": heartbeat["queue_counts"]}, ensure_ascii=False, indent=2))
