#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import agent_task_admission as admission  # noqa: E402
from agent_task_admission import audit_pair, audit_t2  # noqa: E402

PATCH = """diff --git a/a.py b/a.py
index 7898192..6178079 100644
--- a/a.py
+++ b/a.py
@@ -1 +1 @@
-old
+new
"""
BASE = "0123456789abcdef0123456789abcdef01234567"


def make_task(root: Path) -> tuple[dict, Path]:
    task = root / "repo_task" / "task1"
    task.mkdir(parents=True)
    for rel in ("combined.patch",):
        (task / rel).write_text(PATCH)
    (task / "Dockerfile").write_text(
        f"FROM python:3.12\nRUN git clone https://github.com/example/repo repo && cd repo && git checkout {BASE}\n"
    )
    (task / "setup.sh").write_text(
        f"#!/bin/bash\nBASE_COMMIT=\"{BASE}\"\ngit clone https://github.com/example/repo repo\ngit checkout $BASE_COMMIT\n"
    )
    for rel in ("runner.sh", "run_tests.sh", "test_all.sh"):
        (task / rel).write_text("#!/bin/bash\nexit 0\n")
    for feature, prompt in (("feature1", "first"), ("feature2", "second")):
        d = task / feature
        d.mkdir()
        (d / "feature.md").write_text(prompt)
        (d / "feature.patch").write_text(PATCH)
        (d / "tests.patch").write_text(PATCH)
    item = {
        "repo": "repo_task",
        "task": "task1",
        "features": ["feature1", "feature2"],
        "language": "Python",
        "difficulty_quintile": 0,
        "gold_patch_lines": 2 * len(PATCH.splitlines()),
    }
    return item, root


class AdmissionTests(unittest.TestCase):
    def test_static_pass_never_implies_executable_admission(self):
        with tempfile.TemporaryDirectory() as td:
            item, dataset = make_task(Path(td))
            rec = audit_pair(item, dataset)
            self.assertTrue(rec["static_pass"], rec["errors"])
            self.assertFalse(rec["executable_admission"]["admitted"])
            self.assertFalse(rec["executable_admission"]["counts_toward_confirmatory_quota"])
            self.assertIsNone(rec["real_agent_results"]["CIR"])

    def test_optional_test_all_script_is_not_required(self):
        with tempfile.TemporaryDirectory() as td:
            item, dataset = make_task(Path(td))
            (dataset / "repo_task/task1/test_all.sh").unlink()
            rec = audit_pair(item, dataset)
            self.assertTrue(rec["static_pass"], rec["errors"])
            self.assertTrue(rec["static_checks"]["shell_syntax_pass"])
            self.assertFalse(rec["executable_admission"]["admitted"])

    def test_gold_patch_line_mismatch_fails_static_audit(self):
        with tempfile.TemporaryDirectory() as td:
            item, dataset = make_task(Path(td))
            item["gold_patch_lines"] += 1
            rec = audit_pair(item, dataset)
            self.assertFalse(rec["static_pass"])
            self.assertIn("gold-patch-line-count-mismatch", rec["errors"])

    def test_identical_prompts_fail_static_audit(self):
        with tempfile.TemporaryDirectory() as td:
            item, dataset = make_task(Path(td))
            (dataset / "repo_task/task1/feature2/feature.md").write_text("first")
            rec = audit_pair(item, dataset)
            self.assertFalse(rec["static_pass"])
            self.assertIn("feature-prompts-not-distinct", rec["errors"])

    def test_conflicting_base_commits_fail_static_audit(self):
        with tempfile.TemporaryDirectory() as td:
            item, dataset = make_task(Path(td))
            other = "fedcba9876543210fedcba9876543210fedcba98"
            path = dataset / "repo_task/task1/Dockerfile"
            path.write_text(path.read_text().replace(BASE, other))
            rec = audit_pair(item, dataset)
            self.assertFalse(rec["static_pass"])
            self.assertIn("base-revision-not-uniquely-pinned", rec["errors"])

    def test_missing_tests_fail_static_audit(self):
        with tempfile.TemporaryDirectory() as td:
            item, dataset = make_task(Path(td))
            (dataset / "repo_task/task1/feature2/tests.patch").unlink()
            rec = audit_pair(item, dataset)
            self.assertFalse(rec["static_pass"])
            self.assertFalse(rec["static_checks"]["metadata_complete"])

    def test_malformed_patch_fails_static_audit(self):
        with tempfile.TemporaryDirectory() as td:
            item, dataset = make_task(Path(td))
            (dataset / "repo_task/task1/feature1/tests.patch").write_text("not a patch")
            rec = audit_pair(item, dataset)
            self.assertFalse(rec["static_pass"])
            self.assertFalse(rec["static_checks"]["patch_parse_pass"])

    def test_agenticflict_code_without_records_is_zero_replay(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rec = audit_t2(root / "code", root / "archive.tar.gz", root / "clean.zip")
            self.assertFalse(rec["dataset_records_available"])
            self.assertEqual(rec["candidate_record_count"], 0)
            self.assertEqual(rec["independent_executable_replay_count"], 0)
            self.assertIsNone(rec["real_agent_results"]["Delta"])

    def test_nonempty_partial_archive_is_not_dataset_ready(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "archive.tar.gz"
            archive.write_bytes(b"partial download")
            rec = audit_t2(root / "code", archive, root / "clean.zip")
            attempt = rec["download_attempts"][0]
            self.assertTrue(attempt["present_nonempty"])
            self.assertFalse(attempt["size_matches"])
            self.assertIsNone(attempt["observed_md5"])
            self.assertFalse(attempt["integrity_verified"])
            self.assertFalse(rec["dataset_records_available"])
            self.assertEqual(rec["independent_executable_replay_count"], 0)

    def test_verified_archive_does_not_create_replay_or_agent_results(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            payload = b"small verified fixture"
            archive = root / "archive.tar.gz"
            archive.write_bytes(payload)
            with mock.patch.object(admission, "AGENTICFLICT_EXPECTED_BYTES", len(payload)), mock.patch.object(
                admission, "AGENTICFLICT_EXPECTED_MD5", hashlib.md5(payload).hexdigest()
            ):
                rec = audit_t2(root / "code", archive, root / "clean.zip")
            self.assertTrue(rec["dataset_records_available"])
            self.assertTrue(rec["download_attempts"][0]["integrity_verified"])
            self.assertEqual(rec["candidate_record_count"], 0)
            self.assertEqual(rec["independent_executable_replay_count"], 0)
            self.assertIsNone(rec["real_agent_results"]["Pi_obs"])


if __name__ == "__main__":
    unittest.main()
