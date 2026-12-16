#!/usr/bin/env python3
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pipeline import agenticflict_replay as replay


class AgenticFlictReplayTests(unittest.TestCase):
    def test_official_merge_adapter_validation(self):
        experiments = Path(__file__).resolve().parents[1]
        official = experiments / "assets/agenticflict/AgenticFlict"
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "validation"
            p = subprocess.run(
                [sys.executable, "-m", "pipeline.agenticflict_replay_validation", "--official-repo", str(official), "--out", str(out)],
                cwd=experiments, text=True, capture_output=True, timeout=60,
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            report = json.loads((out / "validation.json").read_text())
            self.assertTrue(report["all_checks_pass"])
            self.assertEqual(report["check_count"], 12)
            self.assertEqual(report["independent_executable_t2_replay_count"], 0)
            self.assertEqual(report["real_agent_results"], replay.NULL_AGENT_RESULTS)

    def test_candidate_validation_and_duplicates(self):
        base = hashlib.sha256(b"base").hexdigest()[:40]
        head = hashlib.sha256(b"head").hexdigest()[:40]
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "pr.csv"
            with path.open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=["pr_key", "repo_full_name", "pr_number", "base_oid", "head_oid", "conflict_label"])
                writer.writeheader()
                row = {"pr_key": "o/r#1", "repo_full_name": "o/r", "pr_number": "1", "base_oid": base, "head_oid": head, "conflict_label": "True"}
                writer.writerow(row)
                writer.writerow(row)
                writer.writerow({**row, "pr_key": "o/r#2", "pr_number": "2", "head_oid": "bad"})
            candidates, audit = replay.read_candidates(path)
            self.assertEqual(len(candidates), 1)
            self.assertEqual(audit["input_row_count"], 3)
            self.assertEqual(audit["exclusion_reason_counts"]["duplicate_pr_key"], 1)
            self.assertEqual(audit["exclusion_reason_counts"]["invalid_head_oid"], 1)

    def test_fixed_seed_stratified_selection(self):
        candidates = []
        for i in range(40):
            repo = f"owner/repo{i % 20}"
            candidates.append(replay.normalize_row({
                "pr_key": f"{repo}#{i}", "repo_full_name": repo, "pr_number": str(i),
                "base_oid": hashlib.sha256(f"b{i}".encode()).hexdigest()[:40],
                "head_oid": hashlib.sha256(f"h{i}".encode()).hexdigest()[:40],
                "conflict_label": str(i % 2 == 0),
            }, i + 2))
        selected1, audit1 = replay.select_records(candidates, 20)
        selected2, audit2 = replay.select_records(candidates, 20)
        self.assertEqual([r["pr_key"] for r in selected1], [r["pr_key"] for r in selected2])
        self.assertEqual(audit1["selected_label_counts"], {"True": 10, "False": 10})
        self.assertEqual(audit1["selected_repository_count"], 20)

    def test_production_rejects_non_github_slug(self):
        with self.assertRaises(ValueError):
            replay.public_repo_url("../outside")
        with self.assertRaises(ValueError):
            replay.public_repo_url("https://example.invalid/o/r")
        self.assertEqual(replay.public_repo_url("owner/repo"), "https://github.com/owner/repo.git")

    def test_real_campaign_freezes_seed_and_minimum_sample(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for kwargs in ({"seed": replay.SEED + 1}, {"sample_size": 19}):
                with self.assertRaises(ValueError):
                    replay.run_replay_campaign(root / "missing.csv", root / "official", root / "out", root / "cache", **kwargs)
            self.assertFalse((root / "out").exists())

    def test_raw_closed_row_uses_simulation_oids_and_preserves_github_anchors(self):
        row = replay.normalize_row({
            "pr_key": "owner/repo#7", "repo_full_name": "owner/repo", "pr_number": "7",
            "base_oid": "1" * 40, "head_oid": "2" * 40,
            "base_sim_oid": "3" * 40, "head_sim_oid": "2" * 40,
            "simulation_mode": "closed_base_at_close", "conflict_label": "True",
        }, 2)
        self.assertEqual(row["base_oid"], "3" * 40)
        self.assertEqual(row["head_oid"], "2" * 40)
        self.assertEqual(row["github_base_oid"], "1" * 40)
        self.assertEqual(row["oid_source"], "raw_simulation_oids")

    def test_production_rejects_github_only_clean_table_oids(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            path = root / "clean.csv"
            with path.open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=["pr_key", "repo_full_name", "pr_number", "base_oid", "head_oid", "conflict_label"])
                writer.writeheader()
                writer.writerow({"pr_key": "o/r#1", "repo_full_name": "o/r", "pr_number": "1", "base_oid": "1" * 40, "head_oid": "2" * 40, "conflict_label": "True"})
            with self.assertRaisesRegex(ValueError, "base_sim_oid/head_sim_oid"):
                replay.run_replay_campaign(path, root / "official", root / "out", root / "cache")
            self.assertFalse((root / "out").exists())

    def test_relative_cache_work_and_out_execute_real_git_fixture(self):
        from pipeline.agenticflict_replay_validation import make_fixture

        experiments = Path(__file__).resolve().parents[1]
        official = replay.OfficialMerge(experiments / "assets/agenticflict/AgenticFlict")
        with tempfile.TemporaryDirectory(prefix="agenticflict-relative-", dir=experiments) as td:
            root = Path(td)
            fixture, row = make_fixture(root, "relative", True)
            old_cwd = Path.cwd()
            try:
                os.chdir(experiments)
                relative_root = Path(root.name)
                result = replay.replay_record(
                    row, official, relative_root / "cache", relative_root / "work",
                    relative_root / "out", allow_local_fixture=True,
                    fixture_repo_url=str(fixture),
                )
            finally:
                os.chdir(old_cwd)
            self.assertTrue(result["executable_replay"], result["error"])
            self.assertEqual(result["status"], "textual_conflict")
            self.assertTrue(result["label_match"])
            self.assertTrue(result["cleanup_ok"])
            self.assertTrue(Path(result["result_path"]).is_absolute())
            merge = next(c for c in result["commands"] if "merge" in c["cmd"] and "--no-commit" in c["cmd"])
            self.assertTrue(Path(merge["cwd"]).is_absolute())
            self.assertEqual(result["real_agent_results"], replay.NULL_AGENT_RESULTS)

    def test_summary_keeps_real_agent_metrics_empty(self):
        config = {"evidence_tier": "real_public_record_level_git_replay; NOT real-agent execution", "sample_size": 1}
        results = [{
            "executable_replay": True, "observed_conflict": True, "label_match": True,
            "status": "textual_conflict", "cleanup_ok": True,
        }]
        summary = replay.summarize(config, results, 0)
        self.assertEqual(summary["independent_executable_replay_count"], 1)
        self.assertEqual(summary["confirmatory_real_agent_count"], 0)
        self.assertEqual(summary["real_agent_results"], replay.NULL_AGENT_RESULTS)


if __name__ == "__main__":
    unittest.main()
