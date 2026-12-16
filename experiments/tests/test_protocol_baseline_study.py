import hashlib, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from pipeline import protocol_baseline_study as study
class ProtocolBaselineStudyTests(unittest.TestCase):
    def setUp(self):
        self.td=tempfile.TemporaryDirectory(prefix='protocol-study-test-'); self.out=Path(self.td.name)/'out'; self.out.mkdir()
        (self.out/'protocol.md').write_text('Declare intent, honor lease rejection, use one compatible fallback, release and finish.\n')
    def tearDown(self): self.td.cleanup()
    def run_one(self,kind,config):
        return study.run_cell(self.out,0,kind,config,2026120842)
    def gate(self,kind,source):
        work=Path(self.td.name)/'gate'; work.mkdir(); (work/'task.json').write_text(json.dumps({'kind':kind})); (work/'contract.py').write_text(source); out=Path(self.td.name)/'gate.json'
        env={'PATH':os.environ['PATH'],'TASK_WORKSPACE':str(work),'COMMON_GATE_OUTPUT':str(out)}
        cp=subprocess.run((sys.executable,str(study.GATE)),env=env,capture_output=True,text=True)
        self.assertEqual(cp.returncode,0,cp.stderr); return json.loads(out.read_text())
    def test_matrix_is_factorial_without_redundant_ignore_compatible(self):
        self.assertEqual(len(study.CELLS),7); self.assertEqual(len(set(study.CELLS)),7); self.assertNotIn(('compatible','B-ignore'),study.CELLS)
    def test_common_gate_accepts_compatible_contract(self):
        source=study.BASE['compatible'].replace('def alpha() -> int:\n    return 1','def alpha() -> int:\n    return 2').replace('def beta() -> int:\n    return 2','def beta() -> int:\n    return 9')
        result=self.gate('compatible',source)
        self.assertTrue(all(result[k] for k in ('compile_pass','tests_pass','contract_pass')))
    def test_invalid_runtime_contract_is_task_failure_not_infrastructure(self):
        naive=study.BASE['conflict'].replace('def api() -> int:\n    return 1','def api(value: int) -> int:\n    return value')
        result=self.gate('conflict',naive); self.assertTrue(result['compile_pass']); self.assertFalse(result['tests_pass']); self.assertFalse(result['contract_pass'])
    def test_conflict_A_retains_silent_lost_update(self):
        r=self.run_one('conflict','A'); self.assertEqual(r['status'],'adapter_completed'); self.assertFalse(r['fixture_clean_integration']); self.assertTrue(r['silent_lost_update']); self.assertIsNone(r['agents']['B']['first_errno'])
    def test_conflict_B_uses_protocol_refusal_and_fallback_without_preload(self):
        r=self.run_one('conflict','B'); self.assertTrue(r['fixture_clean_integration']); self.assertEqual(r['agents']['B']['protocol_rejections'],1); self.assertTrue(r['agents']['B']['fallback']); self.assertFalse(r['agents']['B']['ld_preload_present'])
    def test_conflict_B_ignore_is_not_deleted_or_reclassified(self):
        r=self.run_one('conflict','B-ignore'); self.assertFalse(r['fixture_clean_integration']); self.assertTrue(r['agents']['B']['ignored_lease_rejection']); self.assertFalse(r['agents']['B']['behavioral_protocol_compliance']); self.assertTrue(r['agents']['B']['protocol_finish_ack']); self.assertFalse(r['silent_lost_update'])
    def test_conflict_C_uses_real_errno_and_same_fallback(self):
        r=self.run_one('conflict','C'); self.assertTrue(r['fixture_clean_integration']); self.assertEqual(r['agents']['B']['first_errno'],13); self.assertTrue(r['agents']['B']['fallback']); self.assertTrue(r['agents']['B']['ld_preload_present'])
    def test_compatible_B_has_zero_lease_rejections(self):
        r=self.run_one('compatible','B'); self.assertTrue(r['fixture_clean_integration']); self.assertEqual(r['agents']['B']['protocol_rejections'],0); self.assertFalse(r['false_refusal_on_compatible'])
    def test_compatible_C_has_no_false_refusal(self):
        r=self.run_one('compatible','C'); self.assertTrue(r['fixture_clean_integration']); self.assertIsNone(r['agents']['B']['first_errno']); self.assertFalse(r['false_refusal_on_compatible'])
    def test_driver_refuses_to_overwrite_nonempty_output(self):
        target=Path(self.td.name)/'occupied'; target.mkdir(); sentinel=target/'keep'; sentinel.write_text('original')
        cp=subprocess.run((sys.executable,str(ROOT/'pipeline/protocol_baseline_study.py'),'--out',str(target),'--blocks','1'),capture_output=True,text=True)
        self.assertNotEqual(cp.returncode,0); self.assertEqual(sentinel.read_text(),'original'); self.assertIn('non-empty output',cp.stderr)
    def test_frozen_formal_results_and_real_agent_null(self):
        out=ROOT/'results/protocol_baseline_study'; rows=[json.loads(x) for x in (out/'runs.jsonl').read_text().splitlines() if x]
        val=json.loads((out/'validation.json').read_text()); audit=json.loads((out/'audit.json').read_text())
        self.assertEqual(len(rows),42); self.assertEqual(val['checks_passed'],474); self.assertEqual(val['checks_total'],474); self.assertEqual(audit['checks_passed'],25); self.assertEqual(audit['checks_total'],25)
        self.assertTrue(all(v is None for v in val['real_agent_results'].values())); self.assertFalse(val['execution_ready'])
        self.assertEqual(val['raw_runs_sha256'],hashlib.sha256((out/'runs.jsonl').read_bytes()).hexdigest())
if __name__=='__main__': unittest.main()
