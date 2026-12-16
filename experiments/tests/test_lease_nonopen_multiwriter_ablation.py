import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/lease_nonopen_multiwriter_ablation"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class NonopenMultiwriterAblationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = [json.loads(line) for line in (RESULT / "runs.jsonl").read_text().splitlines() if line]
        cls.validation = json.loads((RESULT / "validation.json").read_text())
        cls.audit = json.loads((RESULT / "audit.json").read_text())
        cls.prereg = json.loads((RESULT / "PREREGISTRATION.json").read_text())

    def arm(self, name):
        return [row for row in self.rows if row["arm"] == name]

    def final_text(self, row):
        return Path(row["final_path"]).read_text()

    def test_preregistered_record_and_attempt_partition(self):
        self.assertEqual(len(self.rows), 480)
        self.assertEqual(sum(row["writer_attempts"] for row in self.rows), 2640)
        for name, count in self.prereg["expected_records"].items():
            if name == "total":
                continue
            actual = len([r for r in self.rows if r["arm"] == name]) if name not in ("n3", "n4") else len([r for r in self.rows if f"n{r['n_writers']}" == name])
            self.assertEqual(actual, count)
        self.assertTrue(all(row["outcome_ok"] and not row["infrastructure_error"] for row in self.rows))

    def test_control_retry_chain_contains_every_compatible_retry(self):
        for row in self.arm("control"):
            text = self.final_text(row)
            order = row["close_order"]
            self.assertIn(f"def initial_{order[0]}(", text)
            self.assertTrue(all(f"def retry_{role}(" in text for role in order[1:]))
            self.assertTrue(all(f"def initial_{role}(" not in text for role in order[1:]))
            self.assertEqual(row["writer_attempts"], 2 * len(order) - 1)

    def test_control_conflict_refuses_only_last_retry(self):
        for row in self.arm("control_conflict"):
            text = self.final_text(row)
            order = row["close_order"]
            self.assertNotIn(f"def retry_{order[-1]}(", text)
            self.assertTrue(all(f"def retry_{role}(" in text for role in order[1:-1]))
            self.assertNotIn("def _helper(x, y):", text)
            self.assertEqual(row["writer_reports"][order[-1]]["retry"]["close_errno"], 13)
            self.assertEqual(len([r for r in row["reject_records_parsed"] if r["errno"] == "EACCES"]), 1)

    def test_no_retry_preserves_only_first_commit(self):
        for row in self.arm("no_retry"):
            text = self.final_text(row)
            order = row["close_order"]
            self.assertIn(f"def initial_{order[0]}(", text)
            self.assertTrue(all(f"def initial_{role}(" not in text for role in order[1:]))
            self.assertNotIn("def retry_", text)
            self.assertEqual(row["writer_attempts"], len(order))
            self.assertTrue(all(row["writer_reports"][role]["retry"]["skipped"] for role in order[1:]))

    def test_no_occ_loses_every_intermediate_update(self):
        for row in self.arm("no_occ"):
            text = self.final_text(row)
            order = row["close_order"]
            self.assertIn(f"def initial_{order[-1]}(", text)
            self.assertIn(f"def retry_{order[-1]}(", text)
            for role in order[:-1]:
                self.assertNotIn(f"def initial_{role}(", text)
                if role != order[0]:
                    self.assertNotIn(f"def retry_{role}(", text)
            self.assertFalse(any(r["errno"] == "EAGAIN" for r in row["reject_records_parsed"]))
            self.assertTrue(all(row["writer_reports"][role]["initial"]["close_errno"] is None for role in order))

    def test_no_ast_retains_stale_occ_and_commits_last_conflict(self):
        for row in self.arm("no_ast"):
            text = self.final_text(row)
            order = row["close_order"]
            self.assertIn("def _helper(x, y):", text)
            self.assertIn(f"def retry_{order[-1]}(", text)
            self.assertEqual(row["writer_reports"][order[-1]]["initial"]["close_errno"], 11)
            self.assertIsNone(row["writer_reports"][order[-1]]["retry"]["close_errno"])
            self.assertEqual(row["observed_trace_pairs"], [])
            self.assertEqual(row["ast_observation_channel"], "ablation_disabled_before_client_trace")

    def test_schedule_coverage_and_real_syscall_matrix(self):
        self.assertEqual(set(r["operation"] for r in self.rows), set(self.prereg["operations"]))
        for n in (3, 4):
            self.assertEqual(set(r["close_order"] for r in self.rows if r["n_writers"] == n), set(self.prereg["orders"][str(n)]))
        self.assertTrue(all(len(r["process_returncodes"]) == r["n_writers"] for r in self.rows))
        self.assertTrue(all(all(code == 0 for code in r["process_returncodes"].values()) for r in self.rows))

    def test_stage_and_trace_relations_pass_for_every_record(self):
        for row in self.rows:
            self.assertTrue(row["stage_semantics_ok"])
            self.assertTrue(row["trace_semantics_ok"])
            self.assertTrue(row["reject_semantics_ok"])
            self.assertTrue(all(s["after_initial_ok"] and s["after_retry_ok"] for s in row["stage_results"]))
            for stage in row["stage_results"]:
                if stage["after_initial_sha256"]:
                    self.assertEqual(stage["after_initial_sha256"], stage["expected_after_initial_sha256"])
                if stage["after_retry_sha256"]:
                    self.assertEqual(stage["after_retry_sha256"], stage["expected_after_retry_sha256"])

    def test_frozen_gate_inputs_and_unpromoted_variants(self):
        self.assertEqual(self.validation["frozen_before"], self.validation["frozen_after"])
        for path, expected in self.validation["frozen_after"].items():
            self.assertEqual(sha(path), expected)
        self.assertFalse(self.validation["promoted"])
        self.assertTrue(all(row["socket_path"] is None and row["server_verdicts"] == [] for row in self.rows))

    def test_independent_disk_audit(self):
        self.assertEqual(self.audit["status"], "passed")
        self.assertEqual(self.audit["checks_passed"], self.audit["checks_total"])
        self.assertEqual(self.audit["independent_records_passed"], self.audit["independent_records_total"])
        self.assertEqual(self.audit["independent_records_total"], 480)
        self.assertEqual(self.audit["raw_sha256"], sha(RESULT / "runs.jsonl"))

    def test_development_failure_and_recovery_preserved(self):
        dev1 = json.loads((RESULT.parent / "lease_nonopen_multiwriter_ablation_dev_01/validation.json").read_text())
        dev2 = json.loads((RESULT.parent / "lease_nonopen_multiwriter_ablation_dev_02/validation.json").read_text())
        audit2 = json.loads((RESULT.parent / "lease_nonopen_multiwriter_ablation_dev_02/audit.json").read_text())
        self.assertEqual((dev1["status"], dev1["checks_passed"], dev1["checks_total"]), ("failed", 103, 107))
        self.assertEqual((dev2["status"], dev2["checks_passed"], dev2["checks_total"]), ("passed", 107, 107))
        self.assertEqual((audit2["status"], audit2["independent_records_passed"]), ("passed", 20))

    def test_normal_policy_analysis_separates_injected_failures(self):
        policy = json.loads((RESULT / "POLICY_ANALYSIS.json").read_text())
        self.assertEqual(policy["status"], "passed")
        self.assertEqual(policy["checks_passed"], policy["checks_total"])
        self.assertEqual(policy["totals"]["writer_attempts"], 2640)
        self.assertEqual(policy["totals"]["successful_commit_errno_none"], 1584)
        self.assertEqual(policy["totals"]["stale_occ_EAGAIN"], 960)
        self.assertEqual(policy["totals"]["true_AST_EACCES"], 96)
        self.assertEqual(policy["arms"]["no_occ"]["normal_policy_missed_stale_occ"], 240)
        self.assertEqual(policy["arms"]["no_ast"]["normal_policy_missed_AST_refusal"], 96)
        self.assertEqual(policy["arms"]["no_retry"]["explicit_recovery_skipped_not_an_attempt"], 240)

    def test_real_agent_null_and_driver_snapshot(self):
        for source in (self.validation, self.audit, self.prereg):
            agent = source["real_agent"]
            self.assertTrue(all(value is None for key, value in agent.items() if key != "execution_ready"))
            self.assertFalse(agent["execution_ready"])
        self.assertEqual(sha(RESULT / "driver_snapshot.py"), sha(ROOT / "pipeline/lease_nonopen_multiwriter_ablation.py"))


if __name__ == "__main__":
    unittest.main()
