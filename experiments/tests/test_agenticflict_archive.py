from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from pipeline.agenticflict_archive import inspect_archive


class AgenticFlictArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agenticflict-archive-test-")
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def row(repo="owner/repo", number=1, base="1" * 40, head="2" * 40, label="True"):
        return {
            "pr_key": f"{repo}#{number}",
            "repo_full_name": repo,
            "pr_number": str(number),
            "agent": "fixture",
            "conflict_label": label,
            "simulation_mode": "open",
            "base_oid": base,
            "head_oid": head,
            "base_sim_oid": base,
            "head_sim_oid": head,
        }

    def make_archive(self, tables, name="fixture.tar.gz"):
        path = self.root / name
        with tarfile.open(path, "w:gz") as tf:
            for member_name, text in tables:
                payload = text.encode()
                info = tarfile.TarInfo(member_name)
                info.size = len(payload)
                info.mode = 0o644
                tf.addfile(info, io.BytesIO(payload))
        return path

    @staticmethod
    def csv_text(rows, fields=None):
        fields = fields or [
            "pr_key", "repo_full_name", "pr_number", "agent", "conflict_label",
            "simulation_mode", "base_oid", "head_oid", "base_sim_oid", "head_sim_oid",
        ]
        buf = io.StringIO(newline="")
        writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        return buf.getvalue()

    def expected(self, path):
        data = path.read_bytes()
        return len(data), hashlib.md5(data).hexdigest()

    def test_verified_archive_extracts_only_raw_pr_table_and_preserves_nulls(self):
        text = self.csv_text([
            self.row(),
            self.row(number=2, base="3" * 40, head="4" * 40, label="False"),
        ])
        archive = self.make_archive([
            ("AgenticFlict/data/agenticflict_pr_clean.csv", self.csv_text([self.row(number=99)])),
            ("AgenticFlict/data/agenticflict_pr_raw.csv", text),
            ("../../must-not-extract", "not a destination"),
        ])
        size, md5 = self.expected(archive)
        out = self.root / "out"
        audit = inspect_archive(archive, out, expected_bytes=size, expected_md5=md5)
        self.assertEqual(audit["selected_pr_table"]["version"], "raw")
        self.assertEqual(audit["candidate_audit"]["valid_candidate_count"], 2)
        self.assertEqual(audit["valid_label_counts"], {"False": 1, "True": 1})
        self.assertEqual((out / "pr_table.csv").read_text(), text)
        self.assertEqual(audit["executable_replay_count"], 0)
        self.assertTrue(all(v is None for v in audit["real_agent_results"].values()))
        self.assertFalse((self.root / "must-not-extract").exists())
        self.assertEqual(json.loads((out / "archive_audit.json").read_text())["archive_md5"], md5)

    def test_incomplete_archive_is_rejected_before_output_creation(self):
        archive = self.make_archive([("AgenticFlict/agenticflict_pr_raw.csv", self.csv_text([self.row()]))])
        out = self.root / "out"
        with self.assertRaisesRegex(ValueError, "archive incomplete"):
            inspect_archive(archive, out, expected_bytes=archive.stat().st_size + 1, expected_md5="0" * 32)
        self.assertFalse(out.exists())

    def test_md5_mismatch_is_rejected(self):
        archive = self.make_archive([("AgenticFlict/agenticflict_pr_raw.csv", self.csv_text([self.row()]))])
        with self.assertRaisesRegex(ValueError, "MD5 mismatch"):
            inspect_archive(archive, self.root / "out", expected_bytes=archive.stat().st_size, expected_md5="0" * 32)

    def test_ambiguous_preferred_table_is_rejected(self):
        text = self.csv_text([self.row()])
        archive = self.make_archive([
            ("a/agenticflict_pr_raw.csv", text),
            ("b/agenticflict_pr_raw.csv", text),
        ])
        size, md5 = self.expected(archive)
        with self.assertRaisesRegex(ValueError, "ambiguous raw PR tables"):
            inspect_archive(archive, self.root / "out", expected_bytes=size, expected_md5=md5)

    def test_clean_only_table_cannot_establish_closed_replay_semantics(self):
        row = self.row()
        del row["base_sim_oid"]
        del row["head_sim_oid"]
        fields = [k for k in row if k not in {"base_sim_oid", "head_sim_oid"}]
        archive = self.make_archive([("AgenticFlict/agenticflict_pr_clean.csv", self.csv_text([row], fields))])
        size, md5 = self.expected(archive)
        with self.assertRaisesRegex(ValueError, "requires the RAW table"):
            inspect_archive(archive, self.root / "out", expected_bytes=size, expected_md5=md5)

    def test_missing_required_columns_is_rejected(self):
        archive = self.make_archive([
            ("AgenticFlict/agenticflict_pr_clean.csv", "repo_full_name,pr_number\nowner/repo,1\n"),
        ])
        size, md5 = self.expected(archive)
        with self.assertRaisesRegex(ValueError, "missing required CSV columns"):
            inspect_archive(archive, self.root / "out", expected_bytes=size, expected_md5=md5)


if __name__ == "__main__":
    unittest.main()
