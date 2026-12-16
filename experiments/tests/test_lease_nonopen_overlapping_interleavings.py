import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/lease_nonopen_overlapping_interleavings"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class NonopenOverlappingInterleavingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = [json.loads(x) for x in (RESULT / "runs.jsonl").read_text().splitlines() if x]
        cls.validation = json.loads((RESULT / "validation.json").read_text())
        cls.audit = json.loads((RESULT / "audit.json").read_text())
        cls.policy = json.loads((RESULT / "POLICY_ANALYSIS.json").read_text())
        cls.prereg = json.loads((RESULT / "PREREGISTRATION.json").read_text())

    def arm(self, name):
        return [r for r in self.rows if r["arm"] == name]

    def family(self, name):
        return [r for r in self.rows if r["family"] == name]

    def final_text(self, row):
        return Path(row["final_path"]).read_text()

    def test_preregistered_partition_and_all_records_pass(self):
        self.assertEqual(len(self.rows), 160)
        self.assertEqual(sum(r["writer_attempts"] for r in self.rows), 816)
        self.assertEqual(self.validation["record_partition"], self.prereg["expected_records"])
        self.assertEqual(self.validation["attempt_partition"], self.prereg["expected_writer_attempts"])
        self.assertTrue(all(r["outcome_ok"] and not r["infrastructure_error"] for r in self.rows))
        self.assertEqual({r["operation"] for r in self.rows}, set(self.prereg["operations"]))

    def test_physical_outcome_accounting(self):
        expected = {"correct_admission": 528, "stale_occ_backpressure": 256, "true_refusal": 32}
        self.assertEqual(self.validation["physical_outcomes"], expected)
        self.assertEqual(self.policy["physical_outcomes"], expected)
        self.assertEqual(sum(expected.values()), 816)
        self.assertFalse(any(k in self.validation["physical_outcomes"] for k in ("false_refusal", "missed_refusal", "missed_stale_occ", "other_error")))

    def test_matched_normal_policy_annotations_are_separate(self):
        totals = self.policy["totals"]
        self.assertEqual(totals["normal_policy_missed_stale_occ"], 64)
        self.assertEqual(totals["normal_policy_missed_AST_refusal"], 32)
        self.assertEqual(totals["explicit_recovery_skipped_not_an_attempt"], 64)
        self.assertEqual(totals["writer_attempts"], 816)
        self.assertIn("matched-schedule annotations", self.policy["interpretation_limit"])
        self.assertEqual(self.policy["status"], "passed")

    def test_fresh_chain_has_postcommit_opens_and_control_recovery(self):
        for row in self.family("fresh_chain"):
            self.assertTrue(row["post_commit_opens"])
            text = self.final_text(row)
            if row["arm"] in ("control", "control_conflict", "no_ast"):
                self.assertIn("def initial_A(", text)
                self.assertIn("def initial_C(", text)
            if row["arm"] == "control":
                self.assertIn("def retry_B(", text)
                if row["n_writers"] == 4:
                    self.assertIn("def retry_D(", text)

    def test_preopen_uses_common_initial_base_and_reverse_retry(self):
        for row in self.family("preopen_reverse_retry"):
            self.assertFalse([x for x in row["post_commit_opens"] if x["phase"] == "initial"])
            retry_order = [a["role"] for a in row["attempts"] if a["phase"] == "retry"]
            self.assertEqual(retry_order, list(reversed("ABCD"[:row["n_writers"]][1:])) if row["arm"] != "no_retry" else [])
            if row["arm"] == "control":
                text = self.final_text(row)
                self.assertIn("def initial_A(", text)
                self.assertNotIn("def initial_B(", text)
                self.assertIn("def retry_B(", text)

    def test_control_conflict_refuses_only_registered_retry(self):
        for row in self.arm("control_conflict"):
            refused = [a for a in row["attempts"] if a["outcome"] == "true_refusal"]
            self.assertEqual(len(refused), 1)
            self.assertEqual(refused[0]["phase"], "retry")
            expected_role = "D" if row["family"] == "fresh_chain" and row["n_writers"] == 4 else "B"
            self.assertEqual(refused[0]["role"], expected_role)
            self.assertEqual(refused[0]["report"]["close_errno"], 13)
            self.assertNotIn("def _helper(x, y):", self.final_text(row))

    def test_no_occ_commits_stale_initials_and_loses_overwritten_updates(self):
        for row in self.arm("no_occ"):
            self.assertFalse(any(a["outcome"] == "stale_occ_backpressure" for a in row["attempts"]))
            self.assertTrue(all(a["report"]["close_errno"] is None for a in row["attempts"]))
            text = self.final_text(row)
            if row["family"] == "preopen_reverse_retry":
                self.assertNotIn("def initial_A(", text)
            else:
                self.assertNotIn("def initial_B(", text)
                self.assertIn("def initial_A(", text)
            self.assertIn("def retry_B(", text)
            expected_misses = (1 if row["n_writers"] == 3 else 2) if row["family"] == "fresh_chain" else row["n_writers"] - 1
            self.assertEqual(sum(a["normal_policy_outcome"] == "stale_occ_backpressure" for a in row["attempts"]), expected_misses)

    def test_no_ast_retains_occ_but_commits_conflict(self):
        for row in self.arm("no_ast"):
            self.assertTrue(any(a["outcome"] == "stale_occ_backpressure" for a in row["attempts"]))
            self.assertIn("def _helper(x, y):", self.final_text(row))
            self.assertIn("def retry_B(", self.final_text(row))
            self.assertEqual(row["observed_trace_pairs"], [])
            self.assertEqual(row["ast_observation_channel"], "ablation_disabled_before_client_trace")

    def test_no_retry_skips_recovery_without_attempt_inflation(self):
        for row in self.arm("no_retry"):
            self.assertEqual(row["writer_attempts"], row["n_writers"])
            self.assertNotIn("def retry_", self.final_text(row))
            self.assertEqual(len(row["expected_skipped_recovery"]), row["n_writers"] - 1 if row["family"] == "preopen_reverse_retry" else (1 if row["n_writers"] == 3 else 2))
            self.assertTrue(all(row["writer_reports"][x["role"]]["skipped_recovery"] == ["retry"] for x in row["expected_skipped_recovery"]))

    def test_partial_write_and_parallel_dispatch_requirements(self):
        for row in self.rows:
            self.assertTrue(row["required_partial_windows"])
            self.assertTrue(row["parallel_dispatches"])
            self.assertTrue(row["overlap_semantics_ok"])
            self.assertTrue(all(x["descriptive_only"] for x in row["actual_interval_intersections"]))
        self.assertEqual(self.validation["parallel_dispatch_records"], 160)
        self.assertEqual(self.validation["partial_window_records"], 160)
        self.assertEqual(self.validation["postcommit_open_records"], 144)
        self.assertTrue(self.validation["clock_intersection_descriptive_only"])

    def test_stage_trace_and_chunked_write_evidence(self):
        for row in self.rows:
            for key in ("open_semantics_ok", "write_semantics_ok", "stage_semantics_ok", "close_order_ok", "trace_semantics_ok", "reject_semantics_ok", "attempt_semantics_ok"):
                self.assertTrue(row[key], (row["run_id"], key))
            for attempt in row["attempts"]:
                report = attempt["report"]
                self.assertTrue(report["write_complete"])
                self.assertEqual(len(report["chunks"]), 2)
                self.assertEqual(report["bytes_reported"], report["payload_bytes"])

    def test_independent_audit_development_and_frozen_inputs(self):
        self.assertEqual(self.audit["status"], "passed")
        self.assertEqual(self.audit["checks_passed"], self.audit["checks_total"])
        self.assertEqual(self.audit["independent_records_passed"], 160)
        self.assertEqual(self.audit["raw_sha256"], sha(RESULT / "runs.jsonl"))
        expected = {"01": ("failed", 14, 58), "02": ("failed", 51, 58), "03": ("failed", 46, 58), "04": ("passed", 58, 58)}
        for suffix, values in expected.items():
            dev = json.loads((RESULT.parent / f"lease_nonopen_overlapping_interleavings_dev_{suffix}/validation.json").read_text())
            self.assertEqual((dev["status"], dev["checks_passed"], dev["checks_total"]), values)
        self.assertEqual(self.validation["frozen_before"], self.validation["frozen_after"])
        for path, value in self.validation["frozen_after"].items():
            self.assertEqual(sha(path), value)
        self.assertFalse(self.validation["promoted"])

    def test_real_agent_null_and_code_snapshots(self):
        for source in (self.prereg, self.validation, self.audit, self.policy):
            agent = source["real_agent"]
            self.assertTrue(all(value is None for key, value in agent.items() if key != "execution_ready"))
            self.assertFalse(agent["execution_ready"])
        self.assertEqual(sha(RESULT / "driver_snapshot.py"), sha(ROOT / "pipeline/lease_nonopen_overlapping_interleavings.py"))
        self.assertEqual(sha(RESULT / "audit_snapshot.py"), sha(ROOT / "pipeline/lease_nonopen_overlapping_interleavings_audit.py"))
        self.assertEqual(sha(RESULT / "policy_snapshot.py"), sha(ROOT / "pipeline/lease_nonopen_overlapping_interleavings_policy.py"))


if __name__ == "__main__":
    unittest.main()
