#!/usr/bin/env python3
"""Independent disk-level checks for the source and artifact provenance ledger."""
from __future__ import annotations

import hashlib
import json
import re
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
PROV = ROOT / "experiments/provenance"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


class ProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = json.loads((PROV / "SOURCE_REGISTRY.json").read_text())
        cls.audit = json.loads((PROV / "PROVENANCE_AUDIT.json").read_text())
        cls.rows = [
            json.loads(line)
            for line in (PROV / "ARTIFACT_MANIFEST.jsonl").read_text().splitlines()
            if line.strip()
        ]

    def test_archive_members_are_exactly_covered(self):
        self.assertEqual(len(self.rows), 5955)
        self.assertEqual(len({(r["archive_id"], r["member"]) for r in self.rows}), 5955)
        archives = {
            "v28-source": ROOT / "CMU工作论文_v0.28_源码图件.zip",
            "v28-experiments": ROOT / "零配合写时协调_v0.28_实验包.zip",
        }
        for archive_id, path in archives.items():
            rows = {r["member"]: r for r in self.rows if r["archive_id"] == archive_id}
            with ZipFile(path) as z:
                self.assertEqual(set(rows), set(z.namelist()))
                for info in z.infolist():
                    data = z.read(info)
                    row = rows[info.filename]
                    self.assertEqual(row["bytes"], info.file_size)
                    self.assertEqual(row["crc32"], f"{info.CRC:08x}")
                    self.assertEqual(row["sha256"], sha256_bytes(data))

    def test_literature_locators_and_citation_mapping(self):
        entries = self.registry["literature"]["entries"]
        self.assertEqual(len(entries), 22)
        self.assertTrue(all(e["fields"].get("url") for e in entries))
        registered = {e["citation_key"] for e in entries}
        tex = (ROOT / "paper/main.tex").read_text()
        cited = {
            key.strip()
            for group in re.findall(r"\\cite[tp]?\{([^}]+)\}", tex)
            for key in group.split(",")
        }
        self.assertLessEqual(cited, registered)
        apel = next(e for e in entries if e["citation_key"] == "apel2011semistructured")
        self.assertEqual(apel["fields"]["doi"], "10.1145/2025113.2025141")
        self.assertIn("ESEC/FSE", apel["fields"]["booktitle"])
        self.assertEqual(apel["fields"]["pages"], "190--200")

    def test_t1_all_candidates_and_reference_provenance(self):
        t1 = self.registry["datasets"]["t1_cooperbench"]
        self.assertEqual(len(t1["tasks"]), 40)
        self.assertEqual(len(t1["reference_executions"]), 4)
        self.assertEqual(t1["counts"]["strict_local_public_reference_admission"], 3)
        self.assertEqual(t1["counts"]["post_cleanup_derived_admission"], 4)
        self.assertEqual(t1["counts"]["confirmatory_t1"], 0)
        self.assertEqual(t1["counts"]["confirmatory_real_agent"], 0)
        for task in t1["tasks"]:
            self.assertTrue(task["source_repo_urls"])
            self.assertTrue(task["base_commits"])
            self.assertTrue(all(re.fullmatch(r"[0-9a-f]{40}", c) for c in task["base_commits"]))
            for feature in task["features"].values():
                for source_file in feature["files"].values():
                    self.assertRegex(source_file["sha256"], r"^[0-9a-f]{64}$")
        for execution in t1["reference_executions"]:
            self.assertTrue(execution["public_source"].startswith("https://"))
            self.assertRegex(execution["base_commit"], r"^[0-9a-f]{40}$")
            self.assertRegex(execution["summary"]["sha256"], r"^[0-9a-f]{64}$")
            self.assertFalse(execution["confirmatory_t1_admission"])

    def test_t2_record_and_source_row_hashes(self):
        t2 = self.registry["datasets"]["t2_agenticflict"]
        self.assertEqual(len(t2["records"]), 20)
        self.assertEqual(t2["counts"]["executable"], 18)
        self.assertEqual(t2["counts"]["textual_conflict"], 9)
        self.assertEqual(t2["counts"]["clean_merge"], 9)
        self.assertEqual(t2["counts"]["infrastructure_error"], 2)
        for record in t2["records"]:
            path = ROOT / record["record"]["path"]
            self.assertEqual(sha256(path), record["record"]["sha256"])
            self.assertEqual(sha256(path), record["record_sha256_in_independent_audit"])
            self.assertRegex(record["source_row_sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(record["source_pr_url"].startswith("https://github.com/"))
            for field in ("base_sim_oid", "head_sim_oid", "github_base_oid", "github_head_oid"):
                self.assertRegex(record[field], r"^[0-9a-f]{40}$")
            self.assertTrue(all(v is None for v in record["real_agent_results"].values()))

    def test_real_agent_boundary_and_audit_status(self):
        self.assertEqual(self.audit["status"], "passed")
        self.assertTrue(all(self.audit["checks"].values()))
        self.assertTrue(all(r["real_agent_evidence"] is False for r in self.rows))
        results = self.registry["real_agent_results"]
        for key in ("CIR", "Delta", "Pi", "Pi_obs", "wall", "tail", "throughput", "tokens"):
            self.assertIsNone(results[key])
        self.assertEqual(self.registry["datasets"]["t2_agenticflict"]["counts"]["confirmatory_real_agent"], 0)


if __name__ == "__main__":
    unittest.main()
