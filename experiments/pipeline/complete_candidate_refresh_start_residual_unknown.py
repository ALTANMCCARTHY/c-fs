#!/usr/bin/env python3
"""Close derived candidate refresh and start the ACK5 residual-unknown audit."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import subprocess

PROJECT = Path(__file__).resolve().parents[2]
CAMPAIGN = PROJECT / "experiments/campaign"
DERIVED = PROJECT / "paper/submission/derived_v61"
DONE = "derived-candidate-evidence-refresh-v61"
NEXT = "ast-ack5-residual-unknown-audit-v62"
NOW = datetime.now(timezone(timedelta(hours=8))).isoformat()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


package = json.loads((DERIVED / "PACKAGE_SUMMARY.json").read_text(encoding="utf-8"))
cold = json.loads((DERIVED / "COLD_ZIP_RECEIPT.json").read_text(encoding="utf-8"))
coverage = json.loads((DERIVED / "EVIDENCE_COVERAGE.json").read_text(encoding="utf-8"))
for route in ("sais27", "issta27"):
    assert package["routes"][route]["passed"] is True
    assert cold["routes"][route]["status"] == "passed"
    assert cold["routes"][route]["semantic_checks"] == "472/472"
    assert cold["routes"][route]["nested_audit"] == "33/33"
    assert cold["routes"][route]["root_audit"] == "19/19"
    assert sha(PROJECT / package["routes"][route]["zip_file"]) == package["routes"][route]["zip_sha256"]
assert coverage["submission_ready"] is False
assert coverage["ack5_promoted"] is False
assert all(value is None for key, value in coverage["real_agent_results"].items() if key != "execution_ready")
anchors = {
    "paper/main.pdf": "7b19db1b5c3114df6f39c460d7bdef0164ad8abcfff72626ce1a0240336a928c",
    "paper/main.tex": "f8bada8b7551ceb4183afd4a872eb8fe912c7ac21d3691b1e1f5d92d4bc1ea16",
    "论文初稿_零配合多Agent写时协调.md": "ce1aaab82fd15de21226047eaf4b03c2b56e7a67f9ed62886bcc4ccd67584148",
    "SAIS2027_匿名复现包_candidate.zip": "41b14a805995f1a34593de4d5296aeaf54eafbff6ae4c52bd15bc81763c7b7ef",
    "ISSTA2027_匿名复现包_candidate.zip": "aa57a326e58bc97d56a70a9317380d2d5e1edb78f14724dcb93bc87adce41ff8",
    "experiments/cfs/symbol/symbol_diff.py": "02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4",
}
for relative, expected in anchors.items():
    assert sha(PROJECT / relative) == expected, relative
plan_path = PROJECT / "experiments/results/ast_ack5_residual_unknown/ANALYSIS_PLAN.json"
plan = json.loads(plan_path.read_text(encoding="utf-8"))
assert plan["status"] == "frozen_before_residual_analysis_and_witness_execution"
assert plan["stage_b_concrete_runtime_witnesses"]["status"] == "not_yet_executed"

ps = subprocess.check_output(["ps", "-eo", "pid=,ppid=,stat=,args="], text=True)
defunct = [line.strip() for line in ps.splitlines() if len(line.split(None, 3)) >= 3 and line.split(None, 3)[2].startswith("Z")]

queue_path = CAMPAIGN / "queue.json"
queue = json.loads(queue_path.read_text(encoding="utf-8"))
assert not any(task["id"] == NEXT for task in queue["tasks"])
matched = [task for task in queue["tasks"] if task["id"] == DONE]
assert len(matched) == 1 and matched[0]["status"] == "in_progress"
done = matched[0]
done.update({
    "status": "completed",
    "completed_at": NOW,
    "finished_at": NOW,
    "returncode": 0,
    "result_summary": "v0.61派生SAIS 13页与ISSTA 20物理页/18计数页；PDF 16/16、视觉12/12、复渲染12/12；15包匿名语义证据公开层136769/136769；双ZIP 6887/6887与7318/7318逐成员重读，ZIP外冷复现各42 runs/84 episodes、472/472、33/33、19/19。历史候选与v0.61主稿未改，ACK5未晋升，真实Agent=null，未投稿。",
    "sais_pdf_sha256": coverage["routes"]["sais27"]["candidate_pdf_sha256"],
    "issta_pdf_sha256": coverage["routes"]["issta27"]["candidate_pdf_sha256"],
    "sais_zip_sha256": package["routes"]["sais27"]["zip_sha256"],
    "issta_zip_sha256": package["routes"]["issta27"]["zip_sha256"],
    "coverage": "paper/submission/derived_v61/EVIDENCE_COVERAGE.json",
    "handoff": "paper/submission/derived_v61/HANDOFF.md",
    "real_agent_results": None,
    "submission_ready": False,
})
queue["tasks"].append({
    "id": NEXT,
    "kind": "raw_only_analysis_then_preregistered_runtime_witness",
    "priority": 150,
    "status": "in_progress",
    "attempts": 1,
    "created_at": NOW,
    "started_at": NOW,
    "depends_on": ["ast-ack5-formal-preregistration-gated-matrix-v53"],
    "expected_outputs": [
        "experiments/results/ast_ack5_residual_unknown/ANALYSIS_PLAN.json",
        "experiments/results/ast_ack5_residual_unknown/raw_audit.json",
        "experiments/results/ast_ack5_residual_unknown/raw_audit.md",
        "experiments/results/ast_ack5_residual_unknown/HANDOFF.md"
    ],
    "summary": "先只读分账ACK5五类residual unknown，再冻结具体runtime witness语义；unknown不直接改判漏拒/误拒，稳定默认和ACK5不改，真实Agent=null。",
    "seed": 2026121032,
    "new_gated_writes_stage_a": 0,
    "ack5_promoted": False,
    "real_agent_results": None,
})
counts = Counter(task["status"] for task in queue["tasks"])
expected_counts = {"completed": 88, "pending": 1, "in_progress": 1}
assert dict(counts) == expected_counts, counts
queue["counts"] = expected_counts
queue["queue_counts"] = dict(expected_counts)
queue["updated_at"] = NOW
write_json(queue_path, queue)

heartbeat_path = CAMPAIGN / "heartbeat.json"
heartbeat = json.loads(heartbeat_path.read_text(encoding="utf-8"))
assert heartbeat["iteration"] == 102
assert heartbeat["active"] == [DONE]
heartbeat.update({
    "updated_at": NOW,
    "last_tick": NOW,
    "iteration": 103,
    "status": "running_ack5_residual_unknown_audit_v62",
    "active": [NEXT],
    "last_completed": DONE,
    "last_supplementary": "derived-v61-dual-candidate-zip-and-cold-reproduction-closed",
    "supplementary_checkpoint": "双派生PDF/源稿/匿名语义证据/fresh raw入包；ZIP逐成员与包外冷复现全闭合；未投稿、未晋升、真实Agent=null",
    "next_priority": "执行#52 Stage A：只读分账ACK5五类residual unknown；随后先冻结具体runtime witness预言再执行，不把未知直接改判或泛化",
    "queue_counts": expected_counts,
    "current_work": {
        "id": NEXT,
        "status": "plan_frozen_stage_a_ready",
        "started_at": NOW,
        "plan": "experiments/results/ast_ack5_residual_unknown/ANALYSIS_PLAN.json",
        "plan_sha256": sha(plan_path),
        "formal_raw_sha256": plan["anchors"]["formal_raw_sha256"],
        "new_gated_writes": 0,
        "ack5_promoted": False,
        "real_agent_results": None,
    },
    "latest_checkpoint": {
        "completed_at": NOW,
        "task": DONE,
        "status": "completed_derived_candidates_anonymous_evidence_zip_cold_reproduction_not_submitted",
        "sais_pdf_sha256": coverage["routes"]["sais27"]["candidate_pdf_sha256"],
        "issta_pdf_sha256": coverage["routes"]["issta27"]["candidate_pdf_sha256"],
        "sais_zip_sha256": package["routes"]["sais27"]["zip_sha256"],
        "issta_zip_sha256": package["routes"]["issta27"]["zip_sha256"],
        "zip_reread": "6887/6887 and 7318/7318",
        "cold_reproduction": "each 42 runs/84 episodes;472/472;33/33;19/19",
        "new_formal_experiment_matrix": False,
        "ack5_promoted": False,
        "real_agent_results": None,
        "submission_ready": False,
    },
    "process_recovery": {
        "unexpected_experiment_processes": 0,
        "defunct_processes": len(defunct),
        "checked_at": NOW,
        "action": "derived candidate packaging and both cold ZIP reproductions completed; no experimental process requires recovery",
    },
    "paper": {
        "cmu_version": "0.61",
        "cmu_pages": 88,
        "cmu_pdf_sha256": anchors["paper/main.pdf"],
        "cmu_tex_sha256": anchors["paper/main.tex"],
        "cmu_machine_audit": "19/19 PDF;46/46 joint",
        "cmu_visual_review": "17/17 direct;4/4 independent rerender",
        "cmu_geometry": "88 pages; no out-of-bounds text or anomalous blank pages",
        "chinese_version": "0.61",
        "chinese_validation": "bibliography sync112/112; registry tests5/5; joint46/46",
        "chinese_sha256": anchors["论文初稿_零配合多Agent写时协调.md"],
    },
})
assert heartbeat["real_agent_execution"]["execution_ready"] is False
assert all(value is None for key, value in heartbeat["real_agent_execution"].items() if key != "execution_ready")
write_json(heartbeat_path, heartbeat)

recovery_path = CAMPAIGN / "recovery.json"
recovery = json.loads(recovery_path.read_text(encoding="utf-8"))
recovery.update({
    "updated_at": NOW,
    "task": NEXT,
    "status": "running_ack5_residual_unknown_audit_v62",
    "queue": expected_counts,
    "active": [NEXT],
    "last_completed_task": DONE,
    "last_progress_task": NEXT,
    "next_task": heartbeat["next_priority"],
    "process_recovery": heartbeat["process_recovery"],
    "paper": heartbeat["paper"],
})
recovery["history"].append(f"{NOW} #51闭合：双派生候选、匿名证据与ZIP冷复现全部通过；启动#52 residual-unknown只读审计，真实Agent=null")
write_json(recovery_path, recovery)

entry = f"""
## #51 派生候选与 ZIP 冷复现闭合；#52 residual-unknown 启动（{NOW}）

- SAIS 13页、ISSTA 20物理页／18计数页；PDF 16/16、直接视觉12/12、复渲染12/12。15包匿名语义证据公开层136769/136769，私有完整层384127/384127；公开包不含私有成员名或规则原文。
- 最终SAIS ZIP=`a9695e423c6016350f1dc5ac4e76b3ec6e6d85e09424e3b820a8a3380d34e184`，独立重读6887/6887；ISSTA ZIP=`dcd4e4ce3c2630286df1e530e98248b5832a4ce1a8313106fafd2e178b99450e`，独立重读7318/7318。两套ZIP全新解包后均实际完成42 runs/84 episodes、472/472、33/33、19/19；ISSTA第一次相对输出目录碰撞及第二次独立目录成功均留痕。
- v0.61主稿与历史候选ZIP未改，零新增正式机制矩阵，ACK5未晋升，未投稿。候选仍受作者、COI、venue单选、artifact路由、费用和go/no-go外部门槛约束，真实Agent全部null。
- #52已冻结分析计划并固定seed=2026121032。只读复核v0.53五类residual unknown；unknown继续不计分，不在缺少具体runtime环境时改判漏拒/误拒。Stage B动态witness尚未执行，稳定默认与ACK5候选均未修改。queue=88 completed/1 pending/1 in_progress。
"""
for path in (CAMPAIGN / "research_log.md", CAMPAIGN / "daily/2026-12-10.md"):
    path.write_text(path.read_text(encoding="utf-8").rstrip() + "\n" + entry, encoding="utf-8")

receipt = {
    "schema": "campaign-derived-candidate-refresh-complete-v61",
    "created_at": NOW,
    "iteration": 103,
    "completed": DONE,
    "active": NEXT,
    "queue_counts": expected_counts,
    "package_summary_sha256": sha(DERIVED / "PACKAGE_SUMMARY.json"),
    "cold_zip_receipt_sha256": sha(DERIVED / "COLD_ZIP_RECEIPT.json"),
    "coverage_sha256": sha(DERIVED / "EVIDENCE_COVERAGE.json"),
    "handoff_sha256": sha(DERIVED / "HANDOFF.md"),
    "next_plan_sha256": sha(plan_path),
    "real_agent_results": None,
    "submission_ready": False,
}
write_json(CAMPAIGN / "v61_candidate_refresh_complete_receipt.json", receipt)
print(json.dumps(receipt, ensure_ascii=False, indent=2))
