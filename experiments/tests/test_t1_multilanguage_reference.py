from pathlib import Path
import tempfile
import unittest

from pipeline import t1_multilanguage_reference as probe
from pipeline import t1_rust_reference as rust_probe


class MultilanguageReferenceTests(unittest.TestCase):
    def test_frozen_selection_requires_unique_identity_and_language(self):
        spec = probe.TASK_SPECS[0]
        sample = {"tasks": [{"repo": spec["repo"], "task": spec["task"], "features": spec["features"], "language": spec["language"]}]}
        self.assertEqual(probe.select_frozen_task(sample, spec)["language"], "Python")
        sample["tasks"].append(dict(sample["tasks"][0]))
        with self.assertRaisesRegex(ValueError, "not unique"):
            probe.select_frozen_task(sample, spec)
        sample["tasks"] = [dict(sample["tasks"][0], language="Go")]
        with self.assertRaisesRegex(ValueError, "language mismatch"):
            probe.select_frozen_task(sample, spec)

    def test_five_stage_identities_and_patch_pairs(self):
        spec = dict(probe.TASK_SPECS[0])
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name in ["combined.patch", "feature2/feature.patch", "feature2/tests.patch", "feature4/feature.patch", "feature4/tests.patch"]:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("patch")
            stages = probe.stage_specs(spec, root)
        self.assertEqual([s["name"] for s in stages], ["base", "golden_feature2", "golden_feature4", "combined_gate_feature2", "combined_gate_feature4"])
        self.assertEqual(stages[0]["patches"], [])
        self.assertTrue(all(len(s["patches"]) == 2 for s in stages[1:]))
        self.assertNotEqual(stages[3]["test_patch"], stages[4]["test_patch"])

    def test_python_and_typescript_toolchains_are_pinned(self):
        py = probe.TASK_SPECS[0]
        ts = probe.TASK_SPECS[1]
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "uv.lock").write_text("lock")
            py_plan = probe.dependency_plan(py, work)
            py_test = probe.validation_plan(py, work, Path("/exp"))
            ts_plan = probe.dependency_plan(ts, work)
            ts_test = probe.validation_plan(ts, work, Path("/exp"))
        self.assertEqual(py_plan[0], ["uv", "venv", "--python", "3.11", ".venv"])
        self.assertIn(["uv", "sync"], py_plan)
        self.assertEqual(py_test[0][1][-1], "-q")
        self.assertEqual(ts_plan[0][:3], ["npx", "--yes", "pnpm@8.15.9"])
        self.assertIn("pnpm@8.15.9", ts_test[0][1])
        self.assertIn("--runInBand", ts_test[0][1])

    def test_rust_gate_checks_build_and_tests_without_failure_swallowing(self):
        spec = probe.TASK_SPECS[2]
        with tempfile.TemporaryDirectory() as td:
            exp = Path(td)
            plan = probe.validation_plan(spec, exp, exp)
            env = probe.language_environment(spec, exp / "work", exp)
        self.assertEqual([x[2] for x in plan], ["cargo_build", "cargo_targeted_test", "cargo_full_test"])
        self.assertTrue(all("run_tests.sh" not in " ".join(x[1]) for x in plan))
        self.assertTrue(all("||" not in x[1] for x in plan))
        self.assertEqual(env["RUSTUP_TOOLCHAIN"], "1.80.0")
        self.assertIn(spec["base"], env["CARGO_TARGET_DIR"])

    def test_resume_does_not_repeat_passed_or_failed_by_default(self):
        old = {"source_fingerprint": "abc", "passed": True}
        self.assertTrue(probe.should_resume(old, "abc", False))
        self.assertTrue(probe.should_resume(old, "abc", True))
        self.assertFalse(probe.should_resume(old, "different", False))
        old["passed"] = False
        self.assertTrue(probe.should_resume(old, "abc", False))
        self.assertFalse(probe.should_resume(old, "abc", True))

    def test_failure_classes_and_real_agent_null_stay_separate(self):
        self.assertEqual(probe.stage_status("dependency_install_failed", True), "infrastructure_error")
        self.assertEqual(probe.stage_status("reference_test_failed", True), "reference_test_failed")
        self.assertEqual(probe.stage_status("reference_build_failed", True), "reference_build_failed")
        self.assertEqual(probe.stage_status(None, False), "cleanup_error")
        self.assertTrue(all(v is None for v in probe.NULL_AGENT_RESULTS.values()))

    def test_admission_requires_all_five_stages_and_both_common_gates(self):
        names = ["base", "golden_feature2", "golden_feature4", "combined_gate_feature2", "combined_gate_feature4"]
        stages = [{"stage": n, "passed": True, "cleanup_ok": True, "base_checkout_verified": True, "dependency_install_verified": True} for n in names]
        gates = probe.admission_from_stages(stages)
        self.assertTrue(all(gates.values()))
        stages[4]["passed"] = False
        gates = probe.admission_from_stages(stages)
        self.assertFalse(gates["independent_common_gate_verified"])
        stages[4]["passed"] = True
        stages[1]["dependency_install_verified"] = False
        self.assertFalse(probe.admission_from_stages(stages)["dependency_install_verified"])

    def test_rust_variable_github_setup_is_semantically_accepted(self):
        spec = probe.TASK_SPECS[2]
        setup = (f'REPO_OWNER="typst"\nREPO_NAME="typst"\nBASE_COMMIT="{spec["base"]}"\n'
                 'git clone https://github.com/${REPO_OWNER}/${REPO_NAME}\n')
        identity = rust_probe.semantic_setup_identity(setup, spec)
        self.assertTrue(identity["ok"], identity)
        self.assertTrue(identity["variable_github_url"])

    def test_rust_semantic_setup_rejects_wrong_owner_and_base(self):
        spec = probe.TASK_SPECS[2]
        wrong_owner = (f'REPO_OWNER="other"\nREPO_NAME="typst"\nBASE_COMMIT="{spec["base"]}"\n'
                       'git clone https://github.com/${REPO_OWNER}/${REPO_NAME}\n')
        self.assertFalse(rust_probe.semantic_setup_identity(wrong_owner, spec)["ok"])
        wrong_base = ('REPO_OWNER="typst"\nREPO_NAME="typst"\nBASE_COMMIT="' + '0' * 40 + '"\n'
                      'git clone https://github.com/${REPO_OWNER}/${REPO_NAME}\n')
        self.assertFalse(rust_probe.semantic_setup_identity(wrong_base, spec)["ok"])

    def test_rust_wrapper_reuses_original_stage_executor(self):
        self.assertIs(rust_probe.execute_stage, probe.execute_stage)


if __name__ == "__main__":
    unittest.main()
