#!/usr/bin/env python3
"""Rebuild the v0.29 source registry, v0.28 archive-member manifest, and audit.

The registry is derived from frozen result files, not hand-copied summary prose.
It does not execute agents, merges, reference tests, or network retrieval.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "experiments"
OUT = EXP / "provenance"
SOURCE_ZIP = ROOT / "CMU工作论文_v0.28_源码图件.zip"
EXPERIMENT_ZIP = ROOT / "零配合写时协调_v0.28_实验包.zip"
REGISTRY_PATH = OUT / "SOURCE_REGISTRY.json"
MANIFEST_PATH = OUT / "ARTIFACT_MANIFEST.jsonl"
AUDIT_PATH = OUT / "PROVENANCE_AUDIT.json"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def rel(path: str | Path) -> str:
    p = Path(path)
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except (ValueError, RuntimeError):
        return str(path)


def file_ref(path: Path, *, hash_file: bool = True) -> dict:
    item = {"path": rel(path), "bytes": path.stat().st_size}
    if hash_file:
        item["sha256"] = sha256(path)
    return item


def git_metadata(path: Path) -> dict:
    def run(*args: str) -> str:
        p = subprocess.run(
            ["git", "-C", str(path), *args], text=True, capture_output=True, check=True
        )
        return p.stdout.strip()

    return {
        "path": rel(path),
        "remote": run("remote", "get-url", "origin"),
        "commit": run("rev-parse", "HEAD"),
        "worktree_clean": run("status", "--porcelain") == "",
    }


def evidence_tier(member: str) -> str:
    if member.startswith("experiments/results/agent_task_admission/"):
        return "local_public_reference_or_admission"
    if member.startswith("experiments/assets/cooperbench/"):
        return "public_task_fixture"
    if member.startswith("experiments/results/agenticflict_replay/"):
        return "public_record_replay"
    if member.startswith("experiments/assets/agenticflict/"):
        return "public_official_replay_implementation"
    if "agent_channel_cd_equivalence" in member:
        return "deterministic_algorithm_fixture"
    if "agent_channel_live" in member:
        return "local_process_adapter_surrogate"
    if "agent_protocol_observation" in member:
        return "protocol_observation_adapter"
    if "AGENT_BASELINE_MATRIX" in member or "agent_baseline" in member:
        return "real_agent_empty_accounting"
    if member.startswith("experiments/results/"):
        return "mechanism_algorithm_fixture_or_controlled_microbenchmark"
    if member.startswith("experiments/campaign/"):
        return "campaign_process_record"
    if member.startswith("experiments/"):
        return "research_code_test_or_documentation"
    if member.startswith("paper/") or member.startswith("figures/"):
        return "paper_source_figure_or_render_audit"
    return "project_document_or_milestone"


def build_archive_manifest() -> tuple[list[dict], list[dict]]:
    rows: list[dict] = []
    archives: list[dict] = []
    for archive_id, path in (
        ("v28-source", SOURCE_ZIP),
        ("v28-experiments", EXPERIMENT_ZIP),
    ):
        with ZipFile(path) as z:
            infos = z.infolist()
            files = [i for i in infos if not i.is_dir()]
            assert len(files) == len(infos), f"directory entries are not expected in {path}"
            names = [i.filename for i in files]
            assert len(names) == len(set(names)), f"duplicate member in {path}"
            for info in files:
                data = z.read(info)
                rows.append(
                    {
                        "archive_id": archive_id,
                        "member": info.filename,
                        "bytes": info.file_size,
                        "sha256": sha256_bytes(data),
                        "crc32": f"{info.CRC:08x}",
                        "evidence_tier": evidence_tier(info.filename),
                        "real_agent_evidence": False,
                    }
                )
            archives.append(
                {
                    "archive_id": archive_id,
                    "path": rel(path),
                    "sha256": sha256(path),
                    "bytes": path.stat().st_size,
                    "regular_file_members": len(files),
                    "manifest_rows": len(rows),
                }
            )
    return rows, archives


def parse_bibtex_fields(body: str) -> dict[str, str]:
    """Parse brace-valued BibTeX fields, including several fields on one line."""
    fields: dict[str, str] = {}
    cursor = 0
    while cursor < len(body):
        match = re.search(r"([A-Za-z][\w]*)\s*=\s*\{", body[cursor:])
        if not match:
            break
        key = match.group(1).lower()
        value_start = cursor + match.end()
        depth = 1
        index = value_start
        while index < len(body) and depth:
            char = body[index]
            if char in "{}" and (index == 0 or body[index - 1] != "\\"):
                depth += 1 if char == "{" else -1
            index += 1
        if depth:
            raise ValueError(f"unbalanced BibTeX field: {key}")
        fields[key] = body[value_start:index - 1]
        cursor = index
    return fields


def parse_bibtex(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    entries = []
    for match in re.finditer(r"@(\w+)\{([^,]+),(.*?)\n\}", text, re.S):
        entry_type, key, body = match.groups()
        entries.append(
            {
                "entry_type": entry_type,
                "citation_key": key,
                "fields": parse_bibtex_fields(body),
            }
        )
    return entries


def citation_usage(tex_path: Path) -> dict[str, list[dict]]:
    usage: dict[str, list[dict]] = {}
    section = "preamble"
    for number, line in enumerate(tex_path.read_text(encoding="utf-8").splitlines(), 1):
        sec = re.search(r"\\(section|subsection|subsubsection)\{([^}]*)\}", line)
        if sec:
            section = sec.group(2)
        for group in re.findall(r"\\cite[tp]?\{([^}]+)\}", line):
            for key in group.split(","):
                usage.setdefault(key.strip(), []).append(
                    {"line": number, "section": section}
                )
    return usage


def build_literature() -> tuple[list[dict], list[dict]]:
    bib_path = ROOT / "paper/references.bib"
    usage = citation_usage(ROOT / "paper/main.tex")
    # These URLs are the metadata records used to correct previously incomplete entries.
    verification = {
        "kung1981optimistic": ["https://dl.acm.org/doi/ref/10.1145/319566.319567"],
        "thomson2012calvin": ["https://dl.acm.org/doi/10.1145/2213836.2213838"],
        "shapiro2011crdt": [
            "https://hal.inria.fr/hal-00932836/file/CRDTs_SSS-2011.pdf?ref=https://githubhelp.com",
            "https://www.semanticscholar.org/paper/Conflict-Free-Replicated-Data-Types-Shapiro-Pregui%C3%A7a/af6e869c1bf89d4bff1d56e2a5c06bc71e8d9f81",
        ],
        "apel2011semistructured": ["https://dl.acm.org/doi/10.1145/2025113.2025141"],
        "lessenich2015jdime": ["https://dl.acm.org/doi/ref/10.1007/s10515-014-0151-5"],
        "jimenez2024swebench": ["https://arxiv.org/abs/2310.06770v1"],
        "kassis2026scientificagentskills": ["https://arxiv.org/abs/2609.00065"],
        "seamlock2026": ["https://github.com/lucas-rus/seamlock"],
        "gray1993transaction": [
            "https://www.elsevier.com/books/transaction-processing/gray/978-0-08-051955-5",
            "https://dl.acm.org/doi/book/10.5555/573304",
        ],
    }
    entries = []
    for entry in parse_bibtex(bib_path):
        key = entry["citation_key"]
        fields = entry["fields"]
        entries.append(
            {
                **entry,
                "usage_in_main_tex": usage.get(key, []),
                "verification_sources": verification.get(key, []),
                "verification_status": (
                    "arxiv_v2_metadata_rechecked_2026-12-08"
                    if key == "kassis2026scientificagentskills"
                    else "publisher_or_archive_metadata_rechecked_2026-12-07"
                    if key in verification
                    else "persistent_locator_already_present_in_frozen_bibliography"
                ),
            }
        )
    corrections = [
        {
            "citation_key": "apel2011semistructured",
            "before": "ECOOP 2011; Springer; pages 190--214; no DOI/URL",
            "after": "ESEC/FSE 2011; ACM; pages 190--200; DOI 10.1145/2025113.2025141",
            "reason": "publisher metadata mismatch found during provenance audit",
        },
        {
            "citation_key": "lessenich2015jdime",
            "before": "issue and persistent locator absent",
            "after": "issue 3; DOI 10.1007/s10515-014-0151-5",
            "reason": "publisher metadata completion",
        },
        {
            "citation_key": "kassis2026scientificagentskills",
            "before": "Agarwal Vishal; He Yuxin; Patel Dhruv; Brueckner Alexander M.; primaryClass cs.AI",
            "after": "Agarwal Vinayak; He Yuhuan; Patel Darshil; Brueckner Aubrey M.; primaryClass cs.CL; arXiv v2 revised 2026-09-02",
            "reason": "arXiv v2 author and category mismatch found during v0.37 literature verification",
            "verification_source": "https://arxiv.org/abs/2609.00065",
            "local_snapshot": "experiments/sources/scientific-agent-skills-arxiv-2609.00065.json",
            "local_snapshot_ref": file_ref(ROOT / "experiments/sources/scientific-agent-skills-arxiv-2609.00065.json")
        },
    ]
    return entries, corrections


def build_t1() -> dict:
    validation_path = EXP / "results/agent_task_admission/validation.json"
    multilang_path = EXP / "results/agent_task_admission/multilanguage_reference/summary.json"
    recovered_path = EXP / "results/agent_task_admission/multilanguage_reference/recovered_admission.json"
    cleanup_path = EXP / "results/agent_task_admission/multilanguage_reference/cleanup_recovery.json"
    go_path = EXP / "results/agent_task_admission/executable_probe/summary.json"
    validation = load_json(validation_path)
    multilang = load_json(multilang_path)
    recovered = load_json(recovered_path)
    go = load_json(go_path)
    t1 = validation["t1_cooperbench"]
    tasks = []
    for task in t1["tasks"]:
        item = dict(task)
        item["task_dir"] = rel(item["task_dir"])
        tasks.append(item)
    reference_paths = [
        go_path,
        EXP / "results/agent_task_admission/multilanguage_reference/python_outlines_task1655_feature2_feature4/summary.json",
        EXP / "results/agent_task_admission/multilanguage_reference/typescript_react_hook_form_task85_feature1_feature5/summary.json",
        EXP / "results/agent_task_admission/multilanguage_reference/rust_typst_task6554_feature3_feature9/summary.json",
    ]
    reference_executions = []
    for path in reference_paths:
        data = load_json(path)
        reference_executions.append(
            {
                "summary": file_ref(path),
                "task": data.get("task") or data.get("task_key"),
                "public_source": data["public_source"],
                "base_commit": data["base_commit"],
                "source_fingerprint": data["source_fingerprint"],
                "source_hashes": data["source_hashes"],
                "local_reference_admission": data["local_reference_admission"],
                "base_reference_tests_verified": data["base_reference_tests_verified"],
                "container_execution_verified": data["container_execution_verified"],
                "confirmatory_t1_admission": data["confirmatory_t1_admission"],
                "real_agent_results": data["real_agent_results"],
            }
        )
    sample_path = ROOT / t1["sample_path"].replace(str(ROOT) + "/", "")
    return {
        "evidence_tier": "public_task_fixtures_and_local_public_reference_execution_not_real_agent",
        "cooperbench_repository": git_metadata(ROOT / "agents-compat-matrix/external/CooperBench"),
        "sample": {
            **file_ref(sample_path),
            "seed": validation["seed"],
            "task_count": len(tasks),
        },
        "static_validation": file_ref(validation_path),
        "recovered_multilanguage_view": file_ref(multilang_path),
        "post_cleanup_derived_view": file_ref(recovered_path),
        "cleanup_recovery_log": file_ref(cleanup_path),
        "counts": {
            "frozen_candidates": len(tasks),
            "strict_local_public_reference_admission": multilang["cumulative_local_reference_admission_count"],
            "post_cleanup_derived_admission": recovered["post_cleanup_cumulative_count"],
            "confirmatory_t1": multilang["confirmatory_t1_count"],
            "confirmatory_real_agent": multilang["confirmatory_real_agent_count"],
        },
        "tasks": tasks,
        "reference_executions": reference_executions,
        "adapter_recovery_provenance": multilang["adapter_recovery_provenance"],
        "toolchain": multilang["toolchain"],
        "go_reference_version": go.get("go_version"),
    }


def build_t2() -> dict:
    formal = EXP / "results/agenticflict_replay/formal"
    config_path = formal / "run_config.json"
    summary_path = formal / "summary.json"
    audit_path = formal / "audit.json"
    archive_audit_path = EXP / "results/agenticflict_replay/archive_preflight/archive_audit.json"
    config = load_json(config_path)
    summary = load_json(summary_path)
    audit = load_json(audit_path)
    archive_audit = load_json(archive_audit_path)
    audit_by_key = {r["pr_key"]: r for r in audit["records"]}
    records = []
    for path in sorted((formal / "records").glob("*.json")):
        data = load_json(path)
        key = data["pr_key"]
        records.append(
            {
                "pr_key": key,
                "source_repository": f"https://github.com/{data['repo_full_name']}.git",
                "source_pr_url": f"https://github.com/{data['repo_full_name']}/pull/{data['pr_number']}",
                "record": file_ref(path),
                "record_sha256_in_independent_audit": audit_by_key[key]["record_sha256"],
                "source_row_sha256": data["source_row_sha256"],
                "base_sim_oid": data["base_oid"],
                "head_sim_oid": data["head_oid"],
                "github_base_oid": data["github_base_oid"],
                "github_head_oid": data["github_head_oid"],
                "oid_source": data["oid_source"],
                "simulation_mode": data["simulation_mode"],
                "expected_conflict": data["expected_conflict"],
                "observed_conflict": data["observed_conflict"],
                "status": data["status"],
                "executable_replay": data["executable_replay"],
                "label_match": data["label_match"],
                "official_git_ops_sha256": data["official_git_ops_sha256"],
                "official_repository_commit": data["official_repository"]["head"],
                "real_agent_results": data["real_agent_results"],
            }
        )
    archive_path = ROOT / archive_audit["archive"].replace(str(ROOT) + "/", "")
    csv_path = ROOT / archive_audit["normalized_pr_table"].replace(str(ROOT) + "/", "")
    return {
        "evidence_tier": "real_public_record_level_git_replay_not_real_agent",
        "source_landings": [
            "https://arxiv.org/abs/2604.03551",
            "https://zenodo.org/records/19396917",
            "https://github.com/unlv-evol/AgenticFlict",
        ],
        "official_repository": git_metadata(EXP / "assets/agenticflict/AgenticFlict"),
        "zenodo_v1_archive": {
            **file_ref(archive_path),
            "md5": archive_audit["archive_md5"],
            "expected_bytes": archive_audit["archive_bytes"],
            "expected_md5": archive_audit["archive_md5"],
            "archive_member_count": archive_audit["archive_member_count"],
            "archive_regular_file_bytes": archive_audit["archive_regular_file_bytes"],
        },
        "selected_raw_pr_table": {
            **file_ref(csv_path),
            "member_name": archive_audit["selected_pr_table"]["member_name"],
            "source_row_count": archive_audit["candidate_audit"]["input_row_count"],
            "table_sha256_in_run_config": config["input_csv_sha256"],
        },
        "archive_preflight": file_ref(archive_audit_path),
        "run_config": file_ref(config_path),
        "summary": file_ref(summary_path),
        "independent_audit": file_ref(audit_path),
        "selection": config["selection_audit"],
        "counts": {
            "processed": summary["processed_record_count"],
            "executable": summary["independent_executable_replay_count"],
            "textual_conflict": summary["observed_conflict_count"],
            "clean_merge": summary["status_counts"]["clean_merge"],
            "infrastructure_error": summary["status_counts"]["infrastructure_error"],
            "label_match": summary["label_match_count"],
            "confirmatory_real_agent": summary["confirmatory_real_agent_count"],
        },
        "records": records,
        "development_failure_collections": [
            rel(EXP / "results/agenticflict_replay/formal_relative_path_failure"),
            rel(EXP / "results/agenticflict_replay/formal_github_oid_semantics_failure"),
        ],
    }


def capture_toolchain() -> dict:
    commands = {
        "python": [sys.executable, "--version"],
        "git": ["git", "--version"],
        "latexmk": ["latexmk", "-v"],
        "xelatex": ["xelatex", "--version"],
        "pdftoppm": ["pdftoppm", "-v"],
    }
    records = []
    for name, cmd in commands.items():
        executable = shutil.which(cmd[0]) if not Path(cmd[0]).is_absolute() else cmd[0]
        item = {"name": name, "command": cmd, "executable": executable}
        if executable:
            p = subprocess.run(cmd, text=True, capture_output=True)
            item.update(
                {
                    "returncode": p.returncode,
                    "version_output": (p.stdout + p.stderr).strip().splitlines()[:4],
                }
            )
        else:
            item.update({"returncode": None, "version_output": ["not found"]})
        records.append(item)
    return {
        "scope": "v0.29 provenance/build host capture; historical T1 tool versions are stored separately",
        "platform": platform.platform(),
        "tools": records,
    }


def audit(rows: list[dict], archives: list[dict], registry: dict) -> dict:
    checks = {}
    row_keys = [(r["archive_id"], r["member"]) for r in rows]
    checks["manifest_rows_unique"] = len(row_keys) == len(set(row_keys))
    checks["manifest_row_count"] = len(rows) == 5955
    checks["archive_counts"] = {
        a["archive_id"]: a["regular_file_members"] for a in archives
    } == {"v28-source": 52, "v28-experiments": 5903}
    exact_members = True
    exact_hashes = True
    for archive_id, path in (("v28-source", SOURCE_ZIP), ("v28-experiments", EXPERIMENT_ZIP)):
        actual = [r for r in rows if r["archive_id"] == archive_id]
        by_name = {r["member"]: r for r in actual}
        with ZipFile(path) as z:
            infos = z.infolist()
            exact_members &= set(by_name) == {i.filename for i in infos}
            for info in infos:
                data = z.read(info)
                row = by_name.get(info.filename, {})
                exact_hashes &= (
                    row.get("sha256") == sha256_bytes(data)
                    and row.get("bytes") == info.file_size
                    and row.get("crc32") == f"{info.CRC:08x}"
                )
    checks["archive_members_exactly_covered"] = exact_members
    checks["archive_member_hashes_sizes_crc_recomputed"] = exact_hashes
    checks["bibliography_22_entries"] = len(registry["literature"]["entries"]) == 22
    checks["bibliography_all_have_locators"] = all(
        e["fields"].get("url") for e in registry["literature"]["entries"]
    )
    cited = set(citation_usage(ROOT / "paper/main.tex"))
    registered = {e["citation_key"] for e in registry["literature"]["entries"]}
    checks["all_cited_keys_registered"] = cited <= registered
    checks["t1_40_tasks_registered"] = len(registry["datasets"]["t1_cooperbench"]["tasks"]) == 40
    checks["t1_strict_and_derived_counts_separate"] = (
        registry["datasets"]["t1_cooperbench"]["counts"]["strict_local_public_reference_admission"] == 3
        and registry["datasets"]["t1_cooperbench"]["counts"]["post_cleanup_derived_admission"] == 4
        and registry["datasets"]["t1_cooperbench"]["counts"]["confirmatory_t1"] == 0
    )
    checks["t1_four_reference_executions_registered"] = len(
        registry["datasets"]["t1_cooperbench"]["reference_executions"]
    ) == 4
    checks["t2_20_records_registered"] = len(registry["datasets"]["t2_agenticflict"]["records"]) == 20
    t2_hashes = True
    for record in registry["datasets"]["t2_agenticflict"]["records"]:
        path = ROOT / record["record"]["path"]
        t2_hashes &= (
            sha256(path) == record["record"]["sha256"]
            == record["record_sha256_in_independent_audit"]
        )
    checks["t2_record_hashes_match_independent_audit"] = t2_hashes
    checks["all_rows_explicitly_not_real_agent"] = all(
        r["real_agent_evidence"] is False for r in rows
    )
    real_agent_null = registry["real_agent_results"]
    checks["real_agent_metrics_remain_null"] = all(
        real_agent_null[k] is None
        for k in ("CIR", "Delta", "Pi", "Pi_obs", "wall", "tail", "throughput", "tokens")
    )
    return {
        "schema": "zero-cooperation-provenance-audit-v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "counts": {
            "archive_members": len(rows),
            "literature": len(registry["literature"]["entries"]),
            "t1_candidates": len(registry["datasets"]["t1_cooperbench"]["tasks"]),
            "t1_reference_executions": len(registry["datasets"]["t1_cooperbench"]["reference_executions"]),
            "t2_records": len(registry["datasets"]["t2_agenticflict"]["records"]),
            "evidence_tiers": dict(sorted(Counter(r["evidence_tier"] for r in rows).items())),
        },
        "registry_sha256": sha256(REGISTRY_PATH),
        "manifest_sha256": sha256(MANIFEST_PATH),
        "scope_limit": "Completeness is over both v0.28 archive member sets and registered external inputs; URL presence is not a fresh reachability or content-availability claim.",
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rows, archives = build_archive_manifest()
    # archive manifest_rows is corrected to per-archive counts below.
    counts = Counter(r["archive_id"] for r in rows)
    for archive in archives:
        archive["manifest_rows"] = counts[archive["archive_id"]]
    literature, corrections = build_literature()
    registry = {
        "schema": "zero-cooperation-source-registry-v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "paper_version": "v0.29-provenance",
        "purpose": "Trace every v0.28 archive member and every external dataset, record, repository, literature item and build tool used by the current paper.",
        "coverage_contract": {
            "archive_members": "Every regular-file member of both v0.28 ZIPs has a member path, byte size, CRC32 and SHA-256 row.",
            "external_inputs": "Large or unarchived inputs are represented by stable source locators, commits, OIDs, source-row hashes and/or whole-file hashes.",
            "not_claimed": "No URL reachability guarantee, no retrospective recovery of deleted temporary previews, and no real-agent execution evidence.",
        },
        "archives": archives,
        "datasets": {
            "t1_cooperbench": build_t1(),
            "t2_agenticflict": build_t2(),
        },
        "external_repositories": {
            "seamlock": git_metadata(ROOT / "agents-compat-matrix/external/seamlock"),
        },
        "literature": {
            "bibliography": file_ref(ROOT / "paper/references.bib"),
            "entries": literature,
            "metadata_corrections": corrections,
        },
        "build_toolchain": capture_toolchain(),
        "real_agent_results": {
            "CIR": None,
            "Delta": None,
            "Pi": None,
            "Pi_obs": None,
            "wall": None,
            "tail": None,
            "throughput": None,
            "tokens": None,
            "reason": "No model credentials, real-agent execution or container runtime; surrogate, adapter, fixture and public replay records are not substituted.",
        },
    }
    REGISTRY_PATH.write_text(
        json.dumps(registry, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with MANIFEST_PATH.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    audit_doc = audit(rows, archives, registry)
    AUDIT_PATH.write_text(
        json.dumps(audit_doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    human = f"""# 全量数据与来源留痕（v0.29）

生成时间：{audit_doc['created_at']}。本目录由 `experiments/scripts/build_provenance_v29.py` 从冻结结果和两个 v0.28 ZIP 重建，不执行 Agent、Git 合并或公共参考测试。

## 覆盖范围

- `SOURCE_REGISTRY.json`：22 条文献及其正文引用位置；40 个 T1 候选的来源 URL、base commit 和 fixture 哈希；4 个本地公共参考执行；20 个 T2 PR 的仓库/PR URL、原始行哈希、模拟 OID、GitHub OID、逐记录哈希；CooperBench、AgenticFlict、Seamlock 仓库版本；大型原始输入和构建工具链。
- `ARTIFACT_MANIFEST.jsonl`：两个 v0.28 包的全部 **5,955** 个普通文件成员（源码图件包 52、实验包 5,903），每行含成员路径、字节数、CRC32、SHA-256、证据层级；全部明确标为 `real_agent_evidence=false`。
- `PROVENANCE_AUDIT.json`：重新读取 ZIP 后核对成员集合、哈希、大小、CRC、来源数量、文献 locator、T2 独立审计哈希和真实 Agent 空指标。

## 证据边界

严格 T1 本地公共参考准入为 **3/40**，单独保留的清理恢复派生视图为 **4/40**，正式可执行 T1 为 **0/40**。T2 的 20 条记录是公共记录级 Git replay，不是 Agent 执行。机制、算法 fixture、surrogate/adapter、record replay、本地公共参考和真实 Agent 证据不得互相替代。真实 CIR、Delta、Pi、Pi_obs、wall/tail、吞吐和 token 继续为空。

## 包外输入与限制

AgenticFlict 原始 tar.gz、规范化 PR CSV 和 CooperBench 冻结样本未被伪装成 ZIP 内成员；registry 单独记录其路径、大小、SHA-256，原始 tar 另保留字节数与 MD5，40 个任务和 20 条 PR 另保留 commit/OID/原始行哈希。URL 留痕不等于本轮重新验证其在线可达性。已删除的临时预览不声称可恢复；本清单的“全量”指两个 v0.28 包全成员及 registry 中登记的外部输入。

## 当前文件哈希

- registry：`{audit_doc['registry_sha256']}`
- manifest：`{audit_doc['manifest_sha256']}`
- audit：`{sha256(AUDIT_PATH)}`
- 生成脚本：`{sha256(Path(__file__).resolve())}`

重建命令：`python3 experiments/scripts/build_provenance_v29.py`。独立测试见 `experiments/tests/test_provenance.py`。
"""
    (OUT / "PROVENANCE.md").write_text(human, encoding="utf-8")
    print(json.dumps({
        "status": audit_doc["status"],
        "registry": rel(REGISTRY_PATH),
        "manifest": rel(MANIFEST_PATH),
        "audit": rel(AUDIT_PATH),
        "counts": audit_doc["counts"],
    }, ensure_ascii=False, indent=2))
    return 0 if audit_doc["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
