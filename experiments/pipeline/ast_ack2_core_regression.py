#!/usr/bin/env python3
"""Run the existing core symbol-gate tests with ACK2 injected in isolation.

Only process-local Python globals and a temporary source tree are changed.
Stable and ACK1 files, frozen outputs and submission candidates are untouched.
This is an 11-test core regression, not the complete 299-test campaign suite.
"""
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

ACK1 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack1.py'
ACK2 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack2.py'
STABLE = ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    with tempfile.TemporaryDirectory(prefix='ack2-core-regression-') as td:
        candidate_cfs = Path(td) / 'cfs'
        candidate_symbol = candidate_cfs / 'symbol'
        candidate_symbol.mkdir(parents=True)
        shutil.copyfile(ACK2, candidate_symbol / 'symbol_diff.py')
        symbol_gate.SYMBOL_DIFF = str(ACK2)
        write_paths.CFS_DIR = str(candidate_cfs)
        from tests import test_symbol_gate  # noqa: E402
        suite = unittest.TestLoader().loadTestsFromModule(test_symbol_gate)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        report = {
            'schema': 'ack2-core-symbol-regression-v1', 'tests_run': result.testsRun,
            'failures': len(result.failures), 'errors': len(result.errors),
            'skipped': len(result.skipped), 'passed': result.wasSuccessful() and result.testsRun == 11,
            'stable_diff_sha256': sha(STABLE), 'ack1_diff_sha256': sha(ACK1),
            'ack2_diff_sha256': sha(ACK2), 'gate_sha256': sha(symbol_gate.SYMBOL_SO),
            'injection': 'process-local symbol_gate.SYMBOL_DIFF plus temporary write_paths.CFS_DIR; no on-disk stable source changed',
            'scope': 'existing eleven-scenario matrix, lifetime regressions and write-path coverage; not full campaign or real-agent evidence',
            'full_campaign_regression_completed': False,
            'ack1_promoted': False, 'ack2_promoted': False, 'real_agent_results': None,
        }
        out = ROOT / 'results' / 'ast_decorator_semantics_ack2_core_regression.json'
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not report['passed']:
            raise SystemExit(1)


if __name__ == '__main__':
    main()
