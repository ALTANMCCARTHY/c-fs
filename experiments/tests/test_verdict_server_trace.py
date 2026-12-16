import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pipeline import persistent_symbol as ps
from pipeline import verdict_server_trace as vst
from pipeline.cow_residual_validate import run_stale_retry
from pipeline.granularity import BASE


class VerdictServerTraceTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory(prefix='cfs-verdict-trace-test-')
        self.tmp = Path(self.tmp_obj.name)
        self.server = vst.TraceServer(self.tmp, 'test')
        self.server.start()

    def tearDown(self):
        self.server.stop()
        self.tmp_obj.cleanup()

    def test_decisions_parse_failure_and_shutdown_flush(self):
        cases = (
            ('admit', BASE.replace('return a + b', 'return b + a'), None, False),
            ('conflict', BASE.replace('def api(a, b):', 'def api(a, b, c):'), 13, True),
            ('parse', 'def api(:\n', 13, True),
        )
        for name, candidate, expected_errno, preserve in cases:
            with self.subTest(name=name):
                work = self.tmp / name
                target = ps.prepare(work)
                row = ps.run_writer(work, target, candidate, self.server.socket)
                self.assertEqual(expected_errno, row['close_errno'], row['stderr_tail'])
                self.assertEqual(BASE if preserve else candidate, row['final_text'])
                self.assertEqual(1 if preserve else 0, row['reject_records'])
        self.assertFalse(self.server.traces.exists())
        self.server.stop()
        traces = vst.read_jsonl(self.server.traces)
        self.assertEqual(3, len(traces))
        self.assertEqual(['admit', 'deny', 'deny'], [row['decision'] for row in traces])
        self.assertEqual(['verdict', 'verdict', 'verdict_error'], [row['outcome_event'] for row in traces])
        audit = vst.validate_trace_files(self.tmp)
        self.assertTrue(audit['all_checks'], audit)
        events = vst.read_jsonl(self.server.events)
        self.assertEqual(6, len(events))
        self.assertTrue(all(row['stages_ns']['server_other'] >= 0 for row in traces))

    def test_stale_occ_explicit_retry_and_missing_endpoint(self):
        row = run_stale_retry(self.tmp, self.server.socket)
        self.assertTrue(row['all_checks'], row)
        missing = ps.run_missing_socket(self.tmp)
        self.assertTrue(missing['all_checks'], missing)

    def test_concurrent_independent_files_and_trace_identities(self):
        original_server = ps.Server
        ps.Server = vst.TraceServer
        try:
            result = ps.run_concurrent_independent(self.tmp, rounds=1, n=4)
        finally:
            ps.Server = original_server
        self.assertTrue(result['all_checks'], result)
        trace_path = self.tmp / 'concurrent-stages-00.jsonl'
        traces = vst.read_jsonl(trace_path)
        self.assertEqual(4, len(traces))
        self.assertEqual(4, len({row['verdict_seq'] for row in traces}))
        self.assertTrue(all(row['new_sha256'] for row in traces))

    def test_frozen_gate_server_and_differ_unchanged(self):
        self.assertEqual('1978ef2685a53511eab4d996e2dadd55cd00c328b685664c30b690d61d66d63c',
                         ps.digest(ps.PERSISTENT_SO.with_suffix('.c')))
        self.assertEqual('8f2a2ada963c10bca3358f9a612081cefa029180d59c3832cf43d81c0704007e',
                         ps.digest(ps.PERSISTENT_SO))
        self.assertEqual('3a75da7289efae52480981594a02482e06f4856a5277faf0e77a6042bdb203b0',
                         ps.digest(ps.SERVER))
        self.assertEqual('02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
                         ps.digest(vst.SYMBOL_DIR / 'symbol_diff.py'))
        self.assertNotEqual(ps.digest(ps.SERVER), ps.digest(vst.TRACE_SERVER))

    def test_five_arm_benchmark_smoke_and_analysis(self):
        out = self.tmp / 'benchmark'
        proc = subprocess.run([sys.executable, '-m', 'pipeline.verdict_server_trace_bench',
                               '--out', str(out), '--sizes', '2', '--blocks', '1',
                               '--writes', '2', '--bootstrap', '20'], cwd=vst.ROOT,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout[-3000:] + proc.stderr[-3000:])
        audit = json.loads((out / 'audit.json').read_text())
        summary = json.loads((out / 'summary.json').read_text())
        self.assertTrue(audit['all_checks_pass'], audit)
        self.assertEqual(10, audit['actual_writes'])
        self.assertEqual({'persistent-trace': 2, 'profiled-trace': 2}, audit['matched_trace_rows'])
        self.assertIn('ast_total', summary['sizes']['2']['direct_server_components_ms']['profiled-trace'])


if __name__ == '__main__':
    unittest.main()
