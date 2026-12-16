#!/usr/bin/env python3
"""Verify the official archive and extract only its PR-level replay table.

This module does not replay a merge and never creates real-agent outcomes.  It
streams one regular CSV member to a fixed output path; no tar path is used as a
filesystem destination.  Production verification is pinned to the official byte
count and MD5 before gzip/tar parsing begins.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import tarfile
from typing import Any

from pipeline.agenticflict_replay import (
    NULL_AGENT_RESULTS,
    OFFICIAL_COMMIT,
    read_candidates,
    sha256,
)

SCHEMA = "agenticflict-archive-preflight-v1"
OFFICIAL_BYTES = 148_997_478
OFFICIAL_MD5 = "588815eab05114e4305ec01dfd371cde"
PR_TABLE_RE = re.compile(r"^agenticflict_pr_(raw|clean)\.csv$")


def digest(path: Path, algorithm: str) -> str:
    h = hashlib.new(algorithm)
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic_json(path: Path, value: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def inspect_archive(
    archive: Path,
    out_dir: Path,
    *,
    expected_bytes: int = OFFICIAL_BYTES,
    expected_md5: str = OFFICIAL_MD5,
) -> dict[str, Any]:
    archive = archive.resolve()
    actual_bytes = archive.stat().st_size
    if actual_bytes != expected_bytes:
        raise ValueError(
            f"archive incomplete: bytes={actual_bytes}, expected={expected_bytes}; "
            "resume the existing file rather than treating it as a dataset"
        )
    actual_md5 = digest(archive, "md5")
    if actual_md5 != expected_md5:
        raise ValueError(
            f"archive MD5 mismatch: {actual_md5} != {expected_md5}; "
            "do not replay or silently redownload over the preserved file"
        )
    archive_sha256 = sha256(archive)
    audit_path = out_dir / "archive_audit.json"
    table_path = out_dir / "pr_table.csv"
    if audit_path.exists():
        previous = json.loads(audit_path.read_text())
        if previous.get("archive_sha256") != archive_sha256:
            raise ValueError("existing preflight belongs to a different archive")

    members: list[dict[str, Any]] = []
    table_candidates: list[dict[str, Any]] = []
    suffix_counts: collections.Counter[str] = collections.Counter()
    total_regular_bytes = 0
    with tarfile.open(archive, "r:gz") as tf:
        for member in tf:
            members.append(member)
            suffix = "".join(Path(member.name).suffixes) or "<none>"
            suffix_counts[suffix] += 1
            if not member.isfile():
                continue
            total_regular_bytes += member.size
            match = PR_TABLE_RE.fullmatch(Path(member.name).name)
            if match:
                table_candidates.append({
                    "member_name": member.name,
                    "member_size": member.size,
                    "version": match.group(1),
                })

    if not table_candidates:
        raise ValueError("verified archive contains no agenticflict_pr_{raw,clean}.csv regular file")
    chosen_version = "raw" if any(x["version"] == "raw" for x in table_candidates) else "clean"
    chosen = [x for x in table_candidates if x["version"] == chosen_version]
    if len(chosen) != 1:
        raise ValueError(f"ambiguous {chosen_version} PR tables: {[x['member_name'] for x in chosen]}")
    source = chosen[0]
    if source["member_size"] <= 0:
        raise ValueError("selected PR table is empty")

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / "pr_table.csv.tmp"
    written = 0
    with tarfile.open(archive, "r:gz") as tf:
        member = tf.getmember(source["member_name"])
        if not member.isfile() or member.size != source["member_size"]:
            raise RuntimeError("PR table member changed during a single immutable archive audit")
        stream = tf.extractfile(member)
        if stream is None:
            raise RuntimeError("cannot read selected PR table")
        with stream, tmp.open("wb") as dst:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                dst.write(block)
                written += len(block)
    if written != source["member_size"]:
        raise RuntimeError(f"short PR-table extraction: {written} != {source['member_size']}")
    table_sha256 = sha256(tmp)
    if table_path.exists() and sha256(table_path) != table_sha256:
        raise ValueError("existing pr_table.csv differs from the immutable archive member")
    os.replace(tmp, table_path)

    candidates, candidate_audit = read_candidates(table_path)
    if not candidates:
        raise ValueError("PR table has zero valid replay candidates")
    if chosen_version != "raw" or any(row["oid_source"] != "raw_simulation_oids" for row in candidates):
        raise ValueError(
            "replay preflight requires the RAW table with base_sim_oid/head_sim_oid "
            "for every valid candidate; CLEAN/GitHub-only OIDs are insufficient for closed PRs"
        )
    label_counts = collections.Counter(str(row["conflict_label"]) for row in candidates)
    audit = {
        "schema": SCHEMA,
        "status": "archive_verified_pr_table_ready; replay_not_executed",
        "archive": str(archive),
        "archive_bytes": actual_bytes,
        "archive_md5": actual_md5,
        "archive_sha256": archive_sha256,
        "official_source_commit": OFFICIAL_COMMIT,
        "archive_member_count": len(members),
        "archive_regular_file_bytes": total_regular_bytes,
        "member_suffix_counts": dict(sorted(suffix_counts.items())),
        "pr_table_candidates": table_candidates,
        "selected_pr_table": {**source, "sha256": table_sha256},
        "replay_oid_semantics": "base_sim_oid/head_sim_oid required; original GitHub OIDs preserved separately",
        "normalized_pr_table": str(table_path),
        "candidate_audit": candidate_audit,
        "valid_label_counts": dict(sorted(label_counts.items())),
        "ready_for_frozen_selection": True,
        "executable_replay_count": 0,
        "confirmatory_real_agent_count": 0,
        "real_agent_results": dict(NULL_AGENT_RESULTS),
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "note": (
            "Archive integrity and CSV schema admission only. This step neither runs Git merges "
            "nor supplies CIR, Delta, Pi, Pi_obs, wall/tail, throughput, or token metrics."
        ),
    }
    atomic_json(audit_path, audit)
    return audit


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    experiments = root / "experiments"
    ap = argparse.ArgumentParser()
    ap.add_argument("--archive", type=Path, default=experiments / "assets/agenticflict/AgenticFlict.tar.gz")
    ap.add_argument("--out", type=Path, default=experiments / "results/agenticflict_replay/archive_preflight")
    args = ap.parse_args()
    audit = inspect_archive(args.archive, args.out)
    print(json.dumps(audit, indent=2, sort_keys=True))
    print("NEXT_REPLAY_COMMAND")
    print(
        "cd experiments && python3 -m pipeline.agenticflict_replay "
        f"--pr-csv {args.out / 'pr_table.csv'} --out results/agenticflict_replay/formal"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
