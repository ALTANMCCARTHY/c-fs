#!/usr/bin/env python3
"""Write an external per-member SHA-256 manifest for both final v0.29 ZIPs."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "v0.29_ARTIFACT_MANIFEST.jsonl"
AUDIT = ROOT / "v0.29_artifact_manifest_audit.json"
SUMS = ROOT / "v0.29_SHA256SUMS.txt"
ARCHIVES = {
    "v29-source": ROOT / "CMU工作论文_v0.29_源码图件.zip",
    "v29-experiments": ROOT / "零配合写时协调_v0.29_实验包.zip",
}


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def tier(member: str) -> str:
    if "agent_task_admission" in member:
        return "local_public_reference_or_admission"
    if "agenticflict_replay" in member:
        return "public_record_replay"
    if "agent_channel_cd_equivalence" in member:
        return "deterministic_algorithm_fixture"
    if "agent_channel_live" in member:
        return "local_process_adapter_surrogate"
    if "agent_protocol_observation" in member:
        return "protocol_observation_adapter"
    if member.startswith("experiments/provenance/"):
        return "provenance_ledger"
    if member.startswith("experiments/results/"):
        return "mechanism_algorithm_fixture_or_controlled_microbenchmark"
    if member.startswith("experiments/campaign/"):
        return "campaign_process_record"
    if member.startswith("paper/") or member.startswith("figures/"):
        return "paper_source_figure_or_render_audit"
    return "research_code_test_or_documentation"


def main() -> int:
    rows = []
    crc_ok = True
    exact = True
    hashes_ok = True
    archive_counts = {}
    for archive_id, path in ARCHIVES.items():
        with ZipFile(path) as z:
            crc_ok &= z.testzip() is None
            infos = z.infolist()
            archive_counts[archive_id] = len(infos)
            exact &= len({i.filename for i in infos}) == len(infos)
            for info in infos:
                data = z.read(info)
                row = {
                    "archive_id": archive_id,
                    "member": info.filename,
                    "bytes": info.file_size,
                    "sha256": sha_bytes(data),
                    "crc32": f"{info.CRC:08x}",
                    "evidence_tier": tier(info.filename),
                    "real_agent_evidence": False,
                }
                hashes_ok &= len(data) == info.file_size
                rows.append(row)
    with MANIFEST.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    keys = [(r["archive_id"], r["member"]) for r in rows]
    checks = {
        "zip_crc": crc_ok,
        "unique_archive_members": exact,
        "member_sizes_recomputed": hashes_ok,
        "manifest_rows_unique": len(keys) == len(set(keys)),
        "manifest_16991_rows": len(rows) == 16991,
        "source_71": archive_counts.get("v29-source") == 71,
        "experiments_16920": archive_counts.get("v29-experiments") == 16920,
        "all_not_real_agent": all(r["real_agent_evidence"] is False for r in rows),
        "no_derived_rust_cache": all("target_cache" not in Path(r["member"]).parts for r in rows),
    }
    audit = {
        "schema": "v29-external-artifact-manifest-audit-v1",
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "archive_counts": archive_counts,
        "rows": len(rows),
        "evidence_tiers": dict(sorted(Counter(r["evidence_tier"] for r in rows).items())),
        "archive_sha256": {key: sha(path) for key, path in ARCHIVES.items()},
        "manifest_sha256": sha(MANIFEST),
        "self_reference_policy": "This manifest and audit are external to both ZIPs, like SHA256SUMS; they are not claimed as members of the archives they describe.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    extra = [
        ROOT / "experiments/scripts/audit_v29_archives.py",
        ROOT / "experiments/campaign/logs/package-v29-05.log",
        MANIFEST,
        AUDIT,
    ]
    existing = SUMS.read_text().splitlines()
    known = {line.split("  ", 1)[1] for line in existing if "  " in line}
    for path in extra:
        name = path.relative_to(ROOT).as_posix()
        if name not in known:
            existing.append(f"{sha(path)}  {name}")
    SUMS.write_text("\n".join(existing) + "\n")
    print(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if audit["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
