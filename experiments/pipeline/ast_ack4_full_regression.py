#!/usr/bin/env python3
"""Run full unittest discovery with ACK4 process-local differ injection."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pipeline import symbol_gate, write_paths  # noqa: E402

ACK4 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack4.py'
DIFFER_PATHS = [ROOT / 'cfs' / 'symbol' / f'symbol_diff{suffix}.py' for suffix in ('', '_ack1', '_ack2', '_ack3', '_ack4')]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    started = time.time()
    frozen_before = {str(p.relative_to(ROOT)): sha(p) for p in DIFFER_PATHS}
    with tempfile.TemporaryDirectory(prefix='ack4-full-regression-') as td:
        candidate_cfs = Path(td) / 'cfs'
        candidate_symbol = candidate_cfs / 'symbol'
        candidate_symbol.mkdir(parents=True)
        shutil.copyfile(ACK4, candidate_symbol / 'symbol_diff.py')
        symbol_gate.SYMBOL_DIFF = str(ACK4)
        write_paths.CFS_DIR = str(candidate_cfs)
        os.environ['WG_SYMBOL_DIFF'] = str(ACK4)
        stream = io.StringIO()
        loader = unittest.TestLoader()
        suite = loader.discover(str(ROOT / 'tests'), pattern='test*.py', top_level_dir=str(ROOT))
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
        test_log = ROOT / 'results' / 'ast_indirect_return_ack4_full_regression.log'
        test_log.write_text(stream.getvalue(), encoding='utf-8')
        frozen_after = {str(p.relative_to(ROOT)): sha(p) for p in DIFFER_PATHS}
        passed = result.wasSuccessful() and result.testsRun == 299 and frozen_after == frozen_before
        report = {
            'schema': 'ack4-full-campaign-regression-v1',
            'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
            'tests_run': result.testsRun, 'failures': len(result.failures), 'errors': len(result.errors),
            'skipped': len(result.skipped), 'seconds': time.time() - started,
            'passed': passed,
            'injection': {
                'symbol_gate.SYMBOL_DIFF': str(symbol_gate.SYMBOL_DIFF),
                'WG_SYMBOL_DIFF': os.environ['WG_SYMBOL_DIFF'],
                'write_paths.CFS_DIR': write_paths.CFS_DIR,
                'scope': 'process-local and environment injection plus temporary CFS_DIR; no on-disk stable or candidate source changed',
            },
            'on_disk_default_symbol_diff': str(ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'),
            'frozen_source_hashes_before': frozen_before, 'frozen_source_hashes_after': frozen_after,
            'frozen_sources_unchanged': frozen_before == frozen_after,
            'test_log': str(test_log), 'test_log_sha256': sha(test_log),
            'coverage': 'complete unittest discovery over all current campaign tests including 11 core symbol-gate scenarios',
            'full_campaign_regression_completed': passed,
            'ack4_full_source_propagation_completed': False,
            'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False, 'ack4_promoted': False,
            'real_agent_results': None,
        }
        out = ROOT / 'results' / 'ast_indirect_return_ack4_full_regression.json'
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not passed:
            raise SystemExit(1)


if __name__ == '__main__':
    main()
