#!/usr/bin/env python3
"""Run the complete discovered campaign suite with an isolated AST candidate."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pipeline import symbol_gate, write_paths  # noqa: E402

CANDIDATES = {
    'ack2': ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack2.py',
    'ack3': ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack3.py',
}
OUTPUTS = {
    'ack2': ROOT / 'results' / 'ast_decorator_semantics_ack2_full_regression.json',
    'ack3': ROOT / 'results' / 'ast_nested_factory_ack3_full_regression.json',
}
FROZEN = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack1.py': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'experiments/cfs/symbol/symbol_diff_ack2.py': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'experiments/results/ast_contract_semantics_ack1/runs.jsonl': 'aac301dc1565f75be4cda3e7bc79560ebe0e72d1b38f7e8667288b90d2d08cfc',
    'experiments/results/ast_decorator_semantics_ack2/runs.jsonl': '8cfa12e8c4c149c0d1d763032d9a2a42309dddf71ccfecef3499dfc053f29231',
    'paper/issta27/main.pdf': '4e6b844eaa8b1c5c4e3afb691ddf554934fcc8232ffa8ef0a63b4853d74f2ec9',
    'paper/sais27/main.pdf': 'ef9af513e6b55139b6f63266b306abf13a0a64f66afb8e734720580b3df80b64',
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--candidate', choices=sorted(CANDIDATES), required=True)
    args = ap.parse_args()
    candidate = CANDIDATES[args.candidate]
    frozen_before = {rel: sha(PROJECT / rel) for rel in FROZEN}
    if frozen_before != FROZEN:
        raise SystemExit('frozen anchor mismatch; refusing regression')
    started = time.perf_counter()
    started_at = now()
    with tempfile.TemporaryDirectory(prefix=f'{args.candidate}-full-regression-') as td:
        candidate_cfs = Path(td) / 'cfs'
        candidate_symbol = candidate_cfs / 'symbol'
        candidate_symbol.mkdir(parents=True)
        shutil.copyfile(candidate, candidate_symbol / 'symbol_diff.py')
        symbol_gate.SYMBOL_DIFF = str(candidate)
        write_paths.CFS_DIR = str(candidate_cfs)
        os.environ['WG_SYMBOL_DIFF'] = str(candidate)
        suite = unittest.TestLoader().discover(str(ROOT / 'tests'), pattern='test*.py', top_level_dir=str(ROOT))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        elapsed = time.perf_counter() - started
        frozen_after = {rel: sha(PROJECT / rel) for rel in FROZEN}
        passed = result.wasSuccessful() and result.testsRun == 299 and frozen_after == FROZEN
        report = {
            'schema': 'isolated-ast-candidate-full-campaign-regression-v1',
            'candidate': args.candidate, 'started_at': started_at, 'completed_at': now(),
            'tests_run': result.testsRun, 'failures': len(result.failures),
            'errors': len(result.errors), 'skipped': len(result.skipped),
            'seconds': elapsed, 'passed': passed,
            'candidate_diff_sha256': sha(candidate), 'gate_sha256': sha(symbol_gate.SYMBOL_SO),
            'injection': 'process-local symbol_gate.SYMBOL_DIFF and WG_SYMBOL_DIFF plus temporary write_paths.CFS_DIR; no on-disk stable source changed',
            'discovery': 'unittest discover tests/test*.py with top_level_dir=experiments',
            'scope': 'complete 299-test campaign regression under isolated candidate injection; not a source-propagation claim and not real-agent evidence',
            'full_campaign_regression_completed': passed,
            'full_propagation_completed': False,
            'frozen_anchors_before': frozen_before, 'frozen_anchors_after': frozen_after,
            'frozen_anchors_unchanged': frozen_before == frozen_after == FROZEN,
            'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False,
            'real_agent_results': None,
        }
        OUTPUTS[args.candidate].write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not passed:
            raise SystemExit(1)


if __name__ == '__main__':
    main()
