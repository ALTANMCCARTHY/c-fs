#!/usr/bin/env python3
"""Build and independently verify the v0.21 paper and experiment freezes."""
from pathlib import Path
import hashlib
import json
import zipfile

from package_v20 import build_zip, sha256

ROOT = Path("/home/user/Doubao/chats/38458499645828354")
EXP = ROOT / "experiments"
CAMP = EXP / "campaign"


def main() -> None:
    source_zip = ROOT / "CMU工作论文_v0.21_源码图件.zip"
    experiment_zip = ROOT / "零配合写时协调_v0.21_实验包.zip"
    build_zip(
        ROOT / "CMU工作论文_v0.20_源码图件.zip",
        source_zip,
        {
            "paper/main.pdf": ROOT / "paper/main.pdf",
            "paper/main.tex": ROOT / "paper/main.tex",
            "paper/README.md": ROOT / "paper/README.md",
        },
        {"experiments/results/MILESTONE_v21.md": EXP / "results/MILESTONE_v21.md"},
        removals=("experiments/results/MILESTONE_v20.md",),
    )

    replacements = {
        "experiments/campaign/AGENT_BASELINE_MATRIX.md": CAMP / "AGENT_BASELINE_MATRIX.md",
        "experiments/campaign/daily/2026-12-07.md": CAMP / "daily/2026-12-07.md",
        "experiments/campaign/heartbeat.json": CAMP / "heartbeat.json",
        "experiments/campaign/queue.json": CAMP / "queue.json",
        "experiments/campaign/recovery.json": CAMP / "recovery.json",
        "experiments/campaign/research_log.md": CAMP / "research_log.md",
        "experiments/pipeline/agent_task_admission.py": EXP / "pipeline/agent_task_admission.py",
        "experiments/tests/test_agent_task_admission.py": EXP / "tests/test_agent_task_admission.py",
        "experiments/results/agent_task_admission/validation.json": EXP / "results/agent_task_admission/validation.json",
    }
    additions = {
        "experiments/results/MILESTONE_v21.md": EXP / "results/MILESTONE_v21.md",
        "experiments/results/agent_task_admission/validation_v20_frozen.json": EXP / "results/agent_task_admission/validation_v20_frozen.json",
        "experiments/pipeline/agent_task_admission_v20_frozen.py": EXP / "pipeline/agent_task_admission_v20_frozen.py",
        "experiments/tests/agent_task_admission_v20_frozen_test.py": EXP / "tests/agent_task_admission_v20_frozen_test.py",
        "experiments/pipeline/agenticflict_replay.py": EXP / "pipeline/agenticflict_replay.py",
        "experiments/pipeline/agenticflict_replay_validation.py": EXP / "pipeline/agenticflict_replay_validation.py",
        "experiments/tests/test_agenticflict_replay.py": EXP / "tests/test_agenticflict_replay.py",
        "experiments/scripts/package_v20.py": EXP / "scripts/package_v20.py",
        "experiments/scripts/package_v21.py": EXP / "scripts/package_v21.py",
    }
    log_names = [
        "agent-task-admission-03.log",
        "agent-task-admission-tests-04.log",
        "agenticflict-replay-validation-01.log",
        "agenticflict-replay-validation-02.log",
        "agenticflict-replay-validation-03.log",
        "agenticflict-replay-tests-01.log",
        "agenticflict-replay-tests-02.log",
        "full-suite-25.log",
        "paper-v21-build.log",
        "package-v20-02.log",
        "campaign-sync-v21.log",
    ]
    for name in log_names:
        path = CAMP / "logs" / name
        if path.exists():
            additions[f"experiments/campaign/logs/{name}"] = path
    for variant in ("validation", "validation_v2"):
        directory = EXP / "results/agenticflict_replay" / variant
        for path in sorted(directory.glob("**/*.json")):
            rel = path.relative_to(EXP)
            additions[f"experiments/{rel.as_posix()}"] = path
    build_zip(
        ROOT / "零配合写时协调_v0.20_实验包.zip",
        experiment_zip,
        replacements,
        additions,
        removals=("experiments/results/MILESTONE_v20.md",),
    )

    pdf_sha = sha256(ROOT / "CMU工作论文_零配合多Agent写时协调.pdf")
    tex_sha = sha256(ROOT / "paper/main.tex")
    replay_sha = sha256(EXP / "pipeline/agenticflict_replay.py")
    with zipfile.ZipFile(source_zip) as z:
        assert hashlib.sha256(z.read("paper/main.pdf")).hexdigest() == pdf_sha
        assert hashlib.sha256(z.read("paper/main.tex")).hexdigest() == tex_sha
    with zipfile.ZipFile(experiment_zip) as z:
        assert hashlib.sha256(z.read("experiments/pipeline/agenticflict_replay.py")).hexdigest() == replay_sha
        validation = json.loads(z.read("experiments/results/agenticflict_replay/validation_v2/validation.json"))
        assert validation["all_checks_pass"] and validation["check_count"] == 12
        assert validation["independent_executable_t2_replay_count"] == 0
        assert all(value is None for value in validation["real_agent_results"].values())
        full_log = z.read("experiments/campaign/logs/full-suite-25.log").decode()
        assert "Ran 115 tests in 94.421s" in full_log and full_log.rstrip().endswith("OK")
        queue = json.loads(z.read("experiments/campaign/queue.json"))
        counts = {s: sum(t["status"] == s for t in queue["tasks"]) for s in ("completed", "pending", "in_progress")}
        assert counts == {"completed": 33, "pending": 1, "in_progress": 1}

    files = [
        ROOT / "CMU工作论文_零配合多Agent写时协调.pdf",
        source_zip,
        experiment_zip,
        EXP / "results/MILESTONE_v21.md",
        ROOT / "paper/main.tex",
        EXP / "pipeline/agent_task_admission.py",
        EXP / "pipeline/agenticflict_replay.py",
        EXP / "pipeline/agenticflict_replay_validation.py",
        EXP / "tests/test_agenticflict_replay.py",
        EXP / "results/agenticflict_replay/validation_v2/validation.json",
        CAMP / "logs/full-suite-25.log",
        CAMP / "logs/paper-v21-build.log",
    ]
    sums = ROOT / "v0.21_SHA256SUMS.txt"
    sums.write_text("".join(f"{sha256(path)}  {path.relative_to(ROOT)}\n" for path in files))
    print(json.dumps({
        "content_verification": "pass",
        "pdf_sha256": pdf_sha,
        "source_zip_sha256": sha256(source_zip),
        "experiment_zip_sha256": sha256(experiment_zip),
        "sha256sums_self": sha256(sums),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
