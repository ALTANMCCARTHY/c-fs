import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/lease_nonopen_occ_ttl_ablation"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class NonopenOccTtlAblationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = [json.loads(line) for line in (RESULT / "runs.jsonl").read_text().splitlines() if line]
        cls.validation = json.loads((RESULT / "validation.json").read_text())
        cls.audit = json.loads((RESULT / "audit.json").read_text())
        cls.prereg = json.loads((RESULT / "PREREGISTRATION.json").read_text())

    def arm(self, name):
        return [row for row in self.rows if row["ablation"] == name]

    def test_preregistered_record_and_attempt_partition(self):
        self.assertEqual(len(self.rows), 120)
        self.assertEqual(sum(row["writer_attempts"] for row in self.rows), 344)
        self.assertEqual({name: len(self.arm(name)) for name in self.prereg["expected_records"] if name != "total"},
                         {k: v for k, v in self.prereg["expected_records"].items() if k != "total"})
        self.assertTrue(all(row["ablation_ok"] and not row["infrastructure_error"] for row in self.rows))

    def test_control_and_server_channel_equivalence(self):
        cells = {}
        for name in ("control", "server_on", "server_off"):
            rows = self.arm(name)
            self.assertEqual(len(rows), 16)
            self.assertTrue(all(row["normal_v37_outcome_ok"] for row in rows))
            for row in rows:
                cells.setdefault((row["operation"], row["close_order"], row["block"]), {})[name] = row["final_sha256"]
        self.assertTrue(all(len(set(cell.values())) == 1 and len(cell) == 3 for cell in cells.values()))
        self.assertTrue(all(row["server_verdicts"] for row in self.arm("server_on")))
        self.assertTrue(all(not row["server_verdicts"] and all(row["trace_rows"].values()) for row in self.arm("server_off")))

    def test_no_retry_preserves_first_commit(self):
        for row in self.arm("no_retry"):
            second = row["close_order"][1]
            self.assertEqual(row["writer_attempts"], 2)
            self.assertTrue(row["writer_reports"][second]["retry"]["skipped"])
            self.assertEqual(row["final_sha256"], row["first_committed_sha256"])
            self.assertEqual(row["after_stale_sha256"], row["first_committed_sha256"])

    def test_no_occ_loses_first_update(self):
        for row in self.arm("no_occ"):
            second = row["close_order"][1]
            self.assertIsNone(row["writer_reports"][second]["initial"]["close_errno"])
            self.assertNotEqual(row["after_stale_sha256"], row["first_committed_sha256"])
            self.assertFalse(any(r.get("errno") == "EAGAIN" for r in row["reject_records_parsed"]))
            self.assertTrue(row["ablation_observed"]["first_update_lost"])

    def test_no_ast_retains_occ_but_commits_conflict(self):
        for row in self.arm("no_ast"):
            second = row["close_order"][1]
            self.assertEqual(row["writer_reports"][second]["initial"]["close_errno"], 11)
            self.assertIsNone(row["writer_reports"][second]["retry"]["close_errno"])
            self.assertNotEqual(row["final_sha256"], row["first_committed_sha256"])
            self.assertTrue(row["ablation_observed"]["missed_ast_refusal"])

    def test_client_trace_failure_fails_closed(self):
        for row in self.arm("client_trace_fail"):
            reports = [attempt["report"] for attempt in row["attempts"]]
            self.assertEqual([report["close_errno"] for report in reports], [13, 13, 13])
            self.assertEqual(len(row["reject_records_parsed"]), 3)
            self.assertFalse((Path(row["work"]) / "missing-trace-dir").exists())
            self.assertEqual(row["ablation_observed"]["failure_mode"], "fail_closed_availability_loss")

    def test_ttl_no_ast_preserves_timing_but_commits_all(self):
        rows = self.arm("ttl_no_ast")
        self.assertEqual(len(rows), 8)
        for row in rows:
            report = row["writer_report"]
            expires = row["expires"]
            self.assertLess(report["early"]["close_started_epoch"], expires)
            self.assertLess(report["pending"]["write_finished_epoch"], expires)
            self.assertGreaterEqual(report["pending"]["close_started_epoch"], expires)
            self.assertGreaterEqual(report["late"]["open_epoch"], expires)
            self.assertTrue(all(report[k]["close_errno"] is None for k in ("early", "pending", "late")))
            self.assertEqual(len(set(row["final_sha256"].values())), 1)
            self.assertFalse(row["trace_rows"])

    def test_isolated_builds_and_frozen_sources(self):
        self.assertEqual({b["name"] for b in self.validation["builds"]}, {"no_occ", "no_ast"})
        for build in self.validation["builds"]:
            self.assertEqual(build["returncode"], 0)
            self.assertFalse(build["promoted"])
            self.assertEqual(sha(build["c"]), build["c_sha256"])
            self.assertEqual(sha(build["so"]), build["so_sha256"])
        for path, expected in self.validation["frozen_before"].items():
            self.assertEqual(sha(path), expected)
            self.assertEqual(self.validation["frozen_after"][path], expected)
        self.assertFalse(self.validation["promoted"])

    def test_independent_disk_audit(self):
        self.assertEqual(self.audit["status"], "passed")
        self.assertEqual(self.audit["checks_passed"], self.audit["checks_total"])
        self.assertEqual(self.audit["checks_total"], 17)
        self.assertEqual(self.audit["artifact_members_checked"], 2488)
        self.assertEqual(self.audit["raw_runs_sha256"], sha(RESULT / "runs.jsonl"))

    def test_development_failures_and_recovery_preserved(self):
        root = RESULT.parent
        self.assertTrue((root / "lease_nonopen_occ_ttl_ablation_dev_01/ablation_build/no_occ/build.stderr").is_file())
        self.assertFalse((root / "lease_nonopen_occ_ttl_ablation_dev_01/runs.jsonl").exists())
        self.assertTrue((root / "lease_nonopen_occ_ttl_ablation_dev_02/runs.jsonl").is_file())
        dev3 = json.loads((root / "lease_nonopen_occ_ttl_ablation_dev_03/validation.json").read_text())
        dev4 = json.loads((root / "lease_nonopen_occ_ttl_ablation_dev_04/validation.json").read_text())
        self.assertEqual((dev3["status"], dev3["checks_passed"], dev3["checks_total"]), ("failed", 80, 82))
        self.assertEqual((dev4["status"], dev4["checks_passed"], dev4["checks_total"]), ("passed", 84, 84))

    def test_real_agent_null_and_driver_snapshot(self):
        for source in (self.validation, self.audit, self.prereg):
            agent = source["real_agent"]
            self.assertTrue(all(value is None for key, value in agent.items() if key != "execution_ready"))
            self.assertFalse(agent["execution_ready"])
        self.assertEqual(sha(RESULT / "driver_snapshot.py"), sha(ROOT / "pipeline/lease_nonopen_occ_ttl_ablation.py"))


if __name__ == "__main__":
    unittest.main()
