#!/usr/bin/env python3
"""Build the exact v0.20 freeze from v0.19 packages and frozen artifacts."""
from pathlib import Path
import hashlib
import json
import zipfile

ROOT = Path("/home/user/Doubao/chats/38458499645828354")
EXP = ROOT / "experiments"
CAMP = EXP / "campaign"
TS = "2026-12-07T13:44:37+08:00"


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_snapshots() -> None:
    queue = json.loads((CAMP / "queue.json").read_text())
    queue["updated_at"] = TS
    for task in queue["tasks"]:
        if task["id"] == "agent-task-admission-audit":
            task["status"] = "completed"
            task["finished_at"] = TS
            task["returncode"] = 0
            task["result_summary"] = (
                "T1 40/40静态准入、200/200 patch解析、126/126 shell语法；"
                "可执行T1/T2=0；8项专项与107/107完整回归"
            )
            task["last_log"] = "experiments/campaign/logs/agent-task-admission-02.log"
    paper = {
        "id": "paper-v20",
        "type": "develop",
        "priority": 84,
        "depends_on": ["agent-task-admission-audit"],
        "description": "回填静态任务准入、官方T2来源和可执行零准入；真实Agent结果空白。",
        "status": "completed",
        "attempts": 1,
        "started_at": "2026-12-07T13:30:00+08:00",
        "finished_at": TS,
        "expected_outputs": ["paper/main.pdf", "experiments/results/MILESTONE_v20.md"],
        "result_summary": "37页、17正文图、21文献、107/107测试；最终LaTeX无警告",
        "last_log": "experiments/campaign/logs/paper-v20-build-02.log",
    }
    replay = {
        "id": "agenticflict-record-replay",
        "type": "develop",
        "priority": 83,
        "depends_on": ["agent-task-admission-audit"],
        "description": "校验官方归档并独立replay至少20条固定base/head公共PR记录。",
        "status": "pending",
        "attempts": 0,
        "expected_outputs": [
            "pipeline/agenticflict_replay.py",
            "results/agenticflict_replay/formal/summary.json",
        ],
        "last_log": None,
    }
    existing = {task["id"] for task in queue["tasks"]}
    new_tasks = []
    if "paper-v20" not in existing:
        new_tasks.append(paper)
    if "agenticflict-record-replay" not in existing:
        new_tasks.append(replay)
    if new_tasks:
        index = next(
            i for i, task in enumerate(queue["tasks"])
            if task["id"] == "verdict-audit-append-fd"
        )
        queue["tasks"][index:index] = new_tasks
    write_json(CAMP / "queue_v20_frozen.json", queue)

    heartbeat = {
        "ts": TS,
        "pid": None,
        "status": "active",
        "campaign": "多Agent写时协调14天连续研究",
        "deadline": "2026-12-21T01:00:00+08:00",
        "queue_counts": {"completed": 31, "pending": 2, "in_progress": 0},
        "current": "agenticflict-record-replay",
        "next": "agenticflict-record-replay",
        "host": "vefaas-jgljqffk-wqf764i7ww-dcavm105rmatpn8pm05g-sandbox",
        "note": (
            "v0.20 frozen: 40/40 static T1, 200/200 patch and 126/126 shell checks; "
            "executable T1/T2=0; 107/107 tests; real-agent fields null."
        ),
    }
    write_json(CAMP / "heartbeat_v20_frozen.json", heartbeat)
    recovery = {
        "updated_at": TS,
        "status": "active",
        "last_completed_item": "paper-v20",
        "next_item": "agenticflict-record-replay",
        "in_progress_item": None,
        "pending_budget_guard": False,
        "pending_packages_root": str(ROOT),
        "incomplete_outputs": [
            "AgenticFlict官方归档完整性校验",
            "至少20条独立固定base/head真实记录replay",
            "v0.20冻结包与SHA256SUMS",
        ],
        "last_recovery_check": TS,
        "note": "v0.20已验收；T1仅静态准入，T2归档下载中。真实Agent结果保持null。",
        "last_completed": "agent-task-admission-audit; paper-v20",
    }
    write_json(CAMP / "recovery_v20_frozen.json", recovery)
    research = (CAMP / "research_log.md").read_text().split(
        "\n# 接续：归档完整性与官方 replay 适配器"
    )[0]
    (CAMP / "research_log_v20_frozen.md").write_text(research + "\n")
    daily = (CAMP / "daily/2026-12-07.md").read_text().split("\n## 14:15 增量")[0]
    (CAMP / "daily/2026-12-07_v20_frozen.md").write_text(daily + "\n")


def build_zip(base_zip: Path, out_zip: Path, replacements, additions, removals=()) -> None:
    entries = {}
    with zipfile.ZipFile(base_zip) as source:
        for info in source.infolist():
            entries[info.filename] = source.read(info.filename)
    for name in removals:
        entries.pop(name, None)
    for name, path in list(replacements.items()) + list(additions.items()):
        entries[name] = Path(path).read_bytes()
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        for name in sorted(entries):
            target.writestr(name, entries[name])
    with zipfile.ZipFile(out_zip) as check:
        assert check.testzip() is None
        count = len(check.infolist())
    print(json.dumps({
        "zip": str(out_zip),
        "entries": count,
        "bytes": out_zip.stat().st_size,
        "sha256": sha256(out_zip),
    }, ensure_ascii=False))


def main() -> None:
    make_snapshots()
    build_zip(
        ROOT / "CMU工作论文_v0.19_源码图件.zip",
        ROOT / "CMU工作论文_v0.20_源码图件.zip",
        {
            "paper/main.pdf": ROOT / "paper/main.pdf",
            "paper/main.tex": ROOT / "paper/main.tex",
            "paper/README.md": ROOT / "paper/README.md",
        },
        {"experiments/results/MILESTONE_v20.md": EXP / "results/MILESTONE_v20.md"},
        removals=("experiments/results/MILESTONE_v19.md",),
    )
    replacements = {
        "experiments/campaign/AGENT_BASELINE_MATRIX.md": CAMP / "AGENT_BASELINE_MATRIX.md",
        "experiments/campaign/daily/2026-12-07.md": CAMP / "daily/2026-12-07_v20_frozen.md",
        "experiments/campaign/heartbeat.json": CAMP / "heartbeat_v20_frozen.json",
        "experiments/campaign/queue.json": CAMP / "queue_v20_frozen.json",
        "experiments/campaign/recovery.json": CAMP / "recovery_v20_frozen.json",
        "experiments/campaign/research_log.md": CAMP / "research_log_v20_frozen.md",
        "experiments/pipeline/agent_task_admission.py": EXP / "pipeline/agent_task_admission_v20_frozen.py",
        "experiments/tests/test_agent_task_admission.py": EXP / "tests/agent_task_admission_v20_frozen_test.py",
    }
    additions = {
        "experiments/campaign/AGENT_TASK_ADMISSION.md": CAMP / "AGENT_TASK_ADMISSION.md",
        "experiments/results/MILESTONE_v20.md": EXP / "results/MILESTONE_v20.md",
        "experiments/results/agent_task_admission/validation.json": EXP / "results/agent_task_admission/validation_v20_frozen.json",
        "experiments/results/agent_task_admission/validation_v1_overstrict_test_all.json": EXP / "results/agent_task_admission/validation_v1_overstrict_test_all.json",
        "experiments/assets/agenticflict/AgenticFlict/README.md": EXP / "assets/agenticflict/AgenticFlict/README.md",
        "experiments/assets/agenticflict/AgenticFlict/src/git_ops.py": EXP / "assets/agenticflict/AgenticFlict/src/git_ops.py",
        "experiments/assets/agenticflict/AgenticFlict/LICENSE": EXP / "assets/agenticflict/AgenticFlict/LICENSE",
    }
    log_names = [
        "agent-task-admission-01.log",
        "agent-task-admission-02.log",
        "agent-task-admission-tests-01.log",
        "agent-task-admission-tests-02.log",
        "full-suite-23.log",
        "full-suite-24.log",
        "paper-v20-build.log",
        "paper-v20-build-02.log",
        "agenticflict-clean-download-01.log",
    ]
    for name in log_names:
        path = CAMP / "logs" / name
        if path.exists():
            additions[f"experiments/campaign/logs/{name}"] = path
    build_zip(
        ROOT / "零配合写时协调_v0.19_实验包.zip",
        ROOT / "零配合写时协调_v0.20_实验包.zip",
        replacements,
        additions,
        removals=("experiments/results/MILESTONE_v19.md",),
    )
    files = [
        ROOT / "CMU工作论文_零配合多Agent写时协调.pdf",
        ROOT / "CMU工作论文_v0.20_源码图件.zip",
        ROOT / "零配合写时协调_v0.20_实验包.zip",
        EXP / "results/MILESTONE_v20.md",
        ROOT / "paper/main.tex",
        EXP / "pipeline/agent_task_admission_v20_frozen.py",
        EXP / "tests/agent_task_admission_v20_frozen_test.py",
        EXP / "results/agent_task_admission/validation_v20_frozen.json",
        CAMP / "logs/full-suite-24.log",
        CAMP / "logs/paper-v20-build-02.log",
    ]
    sums = ROOT / "v0.20_SHA256SUMS.txt"
    sums.write_text("".join(f"{sha256(path)}  {path.relative_to(ROOT)}\n" for path in files))
    print(json.dumps({"sha256sums": str(sums), "self_sha256": sha256(sums)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
