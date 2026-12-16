import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from pipeline.t1_multilanguage_cleanup import ARCHIVES, recover
from pipeline.t1_multilanguage_reference import TASK_SPECS


class MultilanguageRecoveryTests(unittest.TestCase):
    def make_root(self, td: str) -> tuple[Path, Path]:
        experiments = Path(td) / "experiments"
        out = experiments / "results/agent_task_admission/multilanguage_reference"
        out.mkdir(parents=True)
        (out / "summary.json").write_text("{}\n")
        go = out.parent / "executable_probe"
        go.mkdir(parents=True)
        (go / "summary.json").write_text('{"local_reference_admission": true}\n')
        return experiments, out

    def stage(self, spec, task_dir, name, *, reference_ok=True, initial_pass=True):
        worktree = task_dir / "work" / f"{name}-deadbeef"
        repo = task_dir / "unused-repo"
        return {
            "stage": name, "failure_class": None if reference_ok else "reference_test_failed",
            "dependency_install_verified": True, "base_checkout_verified": True,
            "passed": initial_pass, "cleanup_ok": initial_pass,
            "commands": [{"cmd": ["git", "-C", str(repo), "worktree", "add", "--detach", str(worktree), spec["base"]]}],
        }

    def test_post_cleanup_admission_is_derived_without_rewriting_stages(self):
        with tempfile.TemporaryDirectory() as td:
            _exp, out = self.make_root(td)
            originals = {}
            for spec in TASK_SPECS:
                task_dir = out / spec["key"]
                stages_dir = task_dir / "stages"
                stages_dir.mkdir(parents=True)
                names = ["base", "golden_a", "golden_b", "combined_gate_a", "combined_gate_b"]
                for name in names:
                    reference_ok = not (spec["language"] == "TypeScript" and name == "combined_gate_b")
                    initial_pass = not ((spec["language"] == "Python" and name == "base") or not reference_ok)
                    data = self.stage(spec, task_dir, name, reference_ok=reference_ok, initial_pass=initial_pass)
                    path = stages_dir / f"{name}.json"
                    path.write_text(json.dumps(data) + "\n")
                    originals[path] = hashlib.sha256(path.read_bytes()).hexdigest()
            result = recover(out)
            recovered = result["post_cleanup_reference_admission"]
            self.assertEqual(recovered["strict_initial_batch_count"], 1)
            self.assertEqual(recovered["post_cleanup_batch_count"], 2)
            self.assertEqual(recovered["post_cleanup_cumulative_count"], 3)
            python = next(t for t in recovered["tasks"] if t["language"] == "Python")
            self.assertFalse(python["strict_initial_local_reference_admission"])
            self.assertTrue(python["local_reference_admission_after_cleanup_recovery"])
            self.assertTrue(all(v is None for v in recovered["real_agent_results"].values()))
            for path, before in originals.items():
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_unsealed_archive_residual_is_whitelisted_and_removed(self):
        with tempfile.TemporaryDirectory() as td:
            experiments, out = self.make_root(td)
            archive_name = "python_outlines_task1655_feature2_feature4__chardet_failure_01"
            spec = next(s for s in TASK_SPECS if s["language"] == "Python")
            work = out / archive_name / "work"
            residual = work / "combined_gate_feature2-unsealed"
            residual.mkdir(parents=True)
            (residual / "partial.txt").write_text("preserved until recovery")
            stage = out / archive_name / "stages"
            stage.mkdir()
            stage_file = stage / "base.json"
            stage_file.write_text('{"original": true}\n')
            before = hashlib.sha256(stage_file.read_bytes()).hexdigest()
            safe = spec["slug"].replace("/", "__")
            repo = experiments / "assets/cooperbench/repo_cache" / f"{safe}__{hashlib.sha1(spec['slug'].encode()).hexdigest()[:12]}"
            repo.mkdir(parents=True)
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
            result = recover(out)
            self.assertTrue(result["all_residuals_removed"])
            self.assertFalse(residual.exists())
            self.assertEqual(result["residual_count_before"], 1)
            self.assertEqual(result["residual_count_after"], 0)
            self.assertEqual(hashlib.sha256(stage_file.read_bytes()).hexdigest(), before)
            self.assertIn(archive_name, ARCHIVES)


if __name__ == "__main__":
    unittest.main()
