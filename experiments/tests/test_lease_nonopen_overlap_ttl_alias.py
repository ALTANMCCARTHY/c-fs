import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / 'results/lease_nonopen_overlap_ttl_alias'

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()

class NonopenOverlapTTLAliasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=[json.loads(x) for x in (RESULT/'runs.jsonl').read_text().splitlines() if x]
        cls.prereg=json.loads((RESULT/'PREREGISTRATION.json').read_text())
        cls.validation=json.loads((RESULT/'validation.json').read_text())
        cls.audit=json.loads((RESULT/'audit.json').read_text())
        cls.policy=json.loads((RESULT/'POLICY_ANALYSIS.json').read_text())

    def select(self,**kw):
        return [r for r in self.rows if all(r[k]==v for k,v in kw.items())]

    def test_preregistered_72_324_partition(self):
        self.assertEqual(len(self.rows),72)
        self.assertEqual(sum(r['writer_attempts'] for r in self.rows),324)
        self.assertEqual(self.validation['record_partition'],self.prereg['expected_records'])
        self.assertEqual(self.validation['attempt_partition'],self.prereg['expected_writer_attempts'])
        self.assertEqual({r['arm'] for r in self.rows},{'control','control_conflict','no_ast'})
        self.assertEqual({r['alias_mode'] for r in self.rows},{'direct','symlink'})
        self.assertEqual({r['ttl_phase'] for r in self.rows},{'early','pending','late'})
        self.assertTrue(all(r['outcome_ok'] and not r['infrastructure_error'] for r in self.rows))

    def test_physical_accounting(self):
        expected={'correct_admission':200,'stale_occ_backpressure':108,'true_refusal':16}
        self.assertEqual(self.validation['physical_outcomes'],expected)
        self.assertEqual(self.policy['physical_outcomes'],expected)
        self.assertEqual(sum(expected.values()),324)

    def test_conflict_refusal_only_before_or_across_expiry(self):
        refused=self.select(arm='control_conflict')
        self.assertEqual(len(refused),24)
        for r in refused:
            hits=[a for a in r['attempts'] if a['outcome']=='true_refusal']
            if r['ttl_phase'] in ('early','pending'):
                self.assertEqual(len(hits),1)
                self.assertEqual((hits[0]['role'],hits[0]['phase'],hits[0]['report']['close_errno']),('B','retry',13))
                self.assertNotIn('def _helper(x, y):',Path(r['final_path']).read_text())
            else:
                self.assertFalse(hits)
                self.assertIn('def _helper(x, y):',Path(r['final_path']).read_text())

    def test_no_ast_ablation_and_late_expiry_are_distinct(self):
        rows=self.select(arm='no_ast')
        self.assertEqual(len(rows),24)
        for r in rows:
            self.assertEqual(r['observed_trace_pairs'],[])
            self.assertEqual(r['ast_observation_channel'],'ablation_disabled_before_client_trace')
            self.assertIn('def _helper(x, y):',Path(r['final_path']).read_text())
        self.assertEqual(self.policy['totals']['normal_policy_missed_AST_refusal'],16)
        self.assertEqual(self.policy['totals']['late_expired_lease_admissions_excluded'],8)
        self.assertEqual(self.policy['additional_executions'],0)

    def test_early_pending_late_wall_clock_predicates(self):
        for r in self.rows:
            report=r['writer_reports']['B']; a=report['attempts']['retry']; exp=r['expires']; waits=report['ttl_waits']
            if r['ttl_phase']=='early':
                self.assertFalse(waits); self.assertLess(a['close_started_epoch'],exp)
            elif r['ttl_phase']=='pending':
                self.assertEqual(len(waits),1); self.assertLess(waits[0]['started_epoch'],exp)
                self.assertGreaterEqual(waits[0]['finished_epoch'],exp)
                self.assertLess(a['open_epoch'],exp)
                self.assertTrue(all(c['finished_epoch']<exp for c in a['chunks']))
                self.assertGreaterEqual(a['close_started_epoch'],exp)
            else:
                self.assertEqual(len(waits),1); self.assertGreaterEqual(a['open_epoch'],exp)

    def test_late_unleased_commit_has_no_final_ast_trace(self):
        for r in self.select(ttl_phase='late'):
            if r['arm']=='no_ast': continue
            final=r['writer_reports']['B']['attempts']['retry']['payload_sha256']
            self.assertFalse(any(new==final for old,new in r['observed_trace_pairs']))
            self.assertIsNone(r['writer_reports']['B']['attempts']['retry']['close_errno'])

    def test_symbolic_link_identity_and_final_target(self):
        for r in self.rows:
            self.assertTrue(r['alias_semantics_ok'])
            if r['alias_mode']=='symlink':
                self.assertEqual(len(r['alias_evidence']),3)
                self.assertTrue(all(x['is_symlink'] and x['same_target_inode'] for x in r['alias_evidence']))
            else:
                self.assertTrue(all(not x['is_symlink'] for x in r['alias_evidence']))
            self.assertEqual(Path(r['final_path']).read_bytes(),Path(r['write_target_path']).read_bytes())

    def test_chunked_writes_stage_trace_and_parallel_dispatch(self):
        for r in self.rows:
            self.assertTrue(r['required_partial_windows'] and r['parallel_dispatches'])
            for key in ('open_semantics_ok','write_semantics_ok','stage_semantics_ok','trace_semantics_ok','reject_semantics_ok','ttl_timing_ok'):
                self.assertTrue(r[key],(r['run_id'],key))
            for a in r['attempts']:
                self.assertEqual(len(a['report']['chunks']),2)
                self.assertEqual(a['report']['bytes_reported'],a['report']['payload_bytes'])
        self.assertEqual(self.validation['parallel_dispatch_records'],72)
        self.assertEqual(self.validation['partial_window_records'],72)

    def test_preopen_reverse_retry_and_fresh_postcommit_open(self):
        for r in self.rows:
            if r['family']=='preopen_reverse_retry':
                self.assertEqual([a['role'] for a in r['attempts'] if a['phase']=='retry'],['C','B'])
            else:
                self.assertTrue(r['post_commit_opens'])
                self.assertEqual([a['role'] for a in r['attempts'] if a['phase']=='retry'],['B'])

    def test_independent_audit_and_development_retained(self):
        self.assertEqual(self.audit['status'],'passed')
        self.assertEqual(self.audit['checks_passed'],self.audit['checks_total'])
        self.assertEqual(self.audit['raw_runs'],72)
        self.assertEqual(self.audit['writer_attempts'],324)
        self.assertEqual(self.audit['raw_runs_sha256'],sha(RESULT/'runs.jsonl'))
        dev=json.loads((RESULT.parent/'lease_nonopen_overlap_ttl_alias_dev_01/validation.json').read_text())
        devaudit=json.loads((RESULT.parent/'lease_nonopen_overlap_ttl_alias_dev_01/audit.json').read_text())
        self.assertEqual((dev['status'],dev['checks_passed'],dev['checks_total']),('passed',100,100))
        self.assertEqual((devaudit['status'],devaudit['checks_passed'],devaudit['checks_total']),('passed',17,17))

    def test_frozen_inputs_and_real_agent_null(self):
        self.assertEqual(self.validation['frozen_before'],self.validation['frozen_after'])
        for path,value in self.validation['frozen_after'].items(): self.assertEqual(sha(path),value)
        for source in (self.prereg,self.validation,self.policy):
            agent=source['real_agent']
            self.assertTrue(all(v is None for k,v in agent.items() if k!='execution_ready'))
            self.assertFalse(agent['execution_ready'])
        self.assertFalse(self.validation['promoted'])

    def test_code_snapshots_and_source_hashes(self):
        self.assertEqual(sha(RESULT/'driver_snapshot.py'),sha(ROOT/'pipeline/lease_nonopen_overlap_ttl_alias.py'))
        self.assertEqual(sha(RESULT/'audit_snapshot.py'),sha(ROOT/'pipeline/lease_nonopen_overlap_ttl_alias_audit.py'))
        self.assertEqual(sha(RESULT/'policy_snapshot.py'),sha(ROOT/'pipeline/lease_nonopen_overlap_ttl_alias_policy.py'))

if __name__=='__main__': unittest.main()
