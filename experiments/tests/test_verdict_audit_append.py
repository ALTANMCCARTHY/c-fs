import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pipeline import persistent_symbol as ps
from pipeline import verdict_audit_append as wga
from pipeline import verdict_server_trace as vst
from pipeline.granularity import BASE


class VerdictAuditAppendTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory(prefix='cfs-verdict-append-test-')
        self.tmp = Path(self.tmp_obj.name)
        self.server = wga.AppendServer(self.tmp, 'test')
        self.server.start()

    def tearDown(self):
        self.server.stop()
        self.tmp_obj.cleanup()

    def test_decisions_parse_failure_and_append_accounting(self):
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
        self.server.stop()
        traces = vst.read_jsonl(self.server.traces)
        self.assertEqual(['admit', 'deny', 'deny'], [row['decision'] for row in traces])
        self.assertTrue(vst.validate_trace_files(self.tmp)['all_checks'])
        audit = wga.validate_append_accounting(self.tmp, min_servers=1)
        self.assertTrue(audit['all_checks'], audit)
        stats = audit['rows'][0]['stats']
        self.assertEqual(6, stats['events'])
        self.assertEqual(6, stats['write_calls'])
        self.assertEqual(stats['bytes_written'], stats['file_bytes'])

    def test_sigkill_request_event_precedes_delay_and_restart_is_explicit(self):
        original = ps.Server
        ps.Server = wga.AppendServer
        try:
            result = ps.run_crash_recovery(self.tmp / 'crash')
        finally:
            ps.Server = original
        self.assertTrue(result['all_checks'], result)
        rows = [json.loads(line) for line in
                result['crash']['server_events_before_kill'].splitlines() if line.strip()]
        self.assertEqual(['request_received'], [row['event'] for row in rows])
        self.assertTrue(result['crash']['checks']['close_eacces'])
        self.assertTrue(result['restart']['checks']['candidate_committed'])

    def test_concurrent_independent_files_and_kernel_append_flag(self):
        self.assertTrue(self.server.proc_fd_flags & os.O_APPEND)
        original = ps.Server
        ps.Server = wga.AppendServer
        try:
            result = ps.run_concurrent_independent(self.tmp / 'concurrent', rounds=1, n=4)
        finally:
            ps.Server = original
        self.assertTrue(result['all_checks'], result)
        self.assertTrue(wga.validate_append_accounting(self.tmp / 'concurrent', min_servers=1)['all_checks'])

    def test_frozen_gate_server_and_base_tracer_unchanged(self):
        self.assertEqual('1978ef2685a53511eab4d996e2dadd55cd00c328b685664c30b690d61d66d63c',
                         ps.digest(ps.PERSISTENT_SO.with_suffix('.c')))
        self.assertEqual('8f2a2ada963c10bca3358f9a612081cefa029180d59c3832cf43d81c0704007e',
                         ps.digest(ps.PERSISTENT_SO))
        self.assertEqual('3a75da7289efae52480981594a02482e06f4856a5277faf0e77a6042bdb203b0',
                         ps.digest(ps.SERVER))
        self.assertEqual('005fa0aeec22a3ce716930428ef39d3c7cf8f5f187c467f1a29920dd044aa85a',
                         ps.digest(vst.TRACE_SERVER))
        self.assertNotEqual(ps.digest(vst.TRACE_SERVER), ps.digest(wga.APPEND_SERVER))

    def test_three_arm_benchmark_smoke_and_analysis(self):
        out = self.tmp / 'benchmark'
        proc = subprocess.run([sys.executable, '-m', 'pipeline.verdict_audit_append_bench',
                               '--out', str(out), '--sizes', '2', '--blocks', '1',
                               '--writes', '2', '--bootstrap', '20'], cwd=wga.ROOT,
                              capture_output=True, text=True, timeout=90)
        self.assertEqual(0, proc.returncode, proc.stdout[-3000:] + proc.stderr[-3000:])
        audit = json.loads((out / 'audit.json').read_text())
        summary = json.loads((out / 'summary.json').read_text())
        self.assertTrue(audit['all_checks_pass'], audit)
        self.assertEqual(6, audit['actual_writes'])
        self.assertEqual({'persistent-openclose': 2, 'persistent-append': 2},
                         audit['matched_trace_rows'])
        components = summary['sizes']['2']['append_minus_openclose_server_components_ms']
        self.assertIn('audit_io_total', components)
        self.assertIn('append_minus_openclose', summary['sizes']['2']['paired_ms'])


if __name__ == '__main__':
    unittest.main()
