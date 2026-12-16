#!/usr/bin/env python3
"""Run the existing core symbol-gate tests with ACK4 injected in isolation."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pipeline import symbol_gate, write_paths  # noqa: E402

STABLE = ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'
ACK1 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack1.py'
ACK2 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack2.py'
ACK3 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack3.py'
ACK4 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack4.py'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    with tempfile.TemporaryDirectory(prefix='ack4-core-regression-') as td:
        candidate_cfs = Path(td) / 'cfs'
        candidate_symbol = candidate_cfs / 'symbol'
        candidate_symbol.mkdir(parents=True)
        shutil.copyfile(ACK4, candidate_symbol / 'symbol_diff.py')
        symbol_gate.SYMBOL_DIFF = str(ACK4)
        write_paths.CFS_DIR = str(candidate_cfs)
        from tests import test_symbol_gate  # noqa: E402
        suite = unittest.TestLoader().loadTestsFromModule(test_symbol_gate)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        report = {
            'schema': 'ack4-core-symbol-regression-v1', 'tests_run': result.testsRun,
            'failures': len(result.failures), 'errors': len(result.errors),
            'skipped': len(result.skipped), 'passed': result.wasSuccessful() and result.testsRun == 11,
            'stable_diff_sha256': sha(STABLE), 'ack1_diff_sha256': sha(ACK1),
            'ack2_diff_sha256': sha(ACK2), 'ack3_diff_sha256': sha(ACK3), 'ack4_diff_sha256': sha(ACK4),
            'gate_sha256': sha(symbol_gate.SYMBOL_SO),
            'injection': 'process-local symbol_gate.SYMBOL_DIFF plus temporary write_paths.CFS_DIR; no on-disk stable source changed',
            'scope': 'existing eleven-scenario matrix, lifetime regressions and write-path coverage; not source propagation or real-agent evidence',
            'full_campaign_regression_completed': False,
            'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False, 'ack4_promoted': False,
            'real_agent_results': None,
        }
        out = ROOT / 'results' / 'ast_indirect_return_ack4_core_regression.json'
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not report['passed']:
            raise SystemExit(1)


if __name__ == '__main__':
    main()
