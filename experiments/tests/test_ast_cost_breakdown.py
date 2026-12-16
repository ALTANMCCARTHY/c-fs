import json
from pathlib import Path
import tempfile
import unittest

from pipeline import analyze_ast_cost as analysis
from pipeline import ast_cost_breakdown as cost


class ASTCostBreakdownTests(unittest.TestCase):
    def test_warm_split_matches_original_contract_differ(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / 'old.py'
            new = Path(tmp) / 'new.py'
            for size in (2, 16, 64, 256):
                old.write_text(cost.make_source(size), encoding='utf-8')
                for conflict, expected, changed in ((False, 'admit', []), (True, 'deny', ['api'])):
                    new.write_text(cost.make_source(size, 7, conflict), encoding='utf-8')
                    measured = cost.split_verdict(old, new)
                    old_contracts = cost.symbol_diff.contracts(old.read_text())
                    new_contracts = cost.symbol_diff.contracts(new.read_text())
                    expected_changed = sorted(k for k in set(old_contracts) | set(new_contracts)
                                              if old_contracts.get(k) != new_contracts.get(k))
                    self.assertEqual(expected_changed, changed)
                    self.assertEqual(expected, measured['result']['decision'])
                    self.assertEqual(changed, measured['result']['changed_symbols'])
                    self.assertGreater(measured['phases_ms']['total_ms'], 0)
                    for phase in ('read_old_ms', 'read_new_ms', 'parse_old_ms', 'parse_new_ms',
                                  'extract_old_ms', 'extract_new_ms', 'compare_json_ms'):
                        self.assertGreaterEqual(measured['phases_ms'][phase], 0)

    def test_conflict_changes_only_api_signature(self):
        base = cost.make_source(32, 0, False)
        admit = cost.make_source(32, 9, False)
        deny = cost.make_source(32, 9, True)
        old = cost.symbol_diff.contracts(base)
        self.assertEqual([], [k for k in set(old) | set(cost.symbol_diff.contracts(admit))
                              if old.get(k) != cost.symbol_diff.contracts(admit).get(k)])
        new = cost.symbol_diff.contracts(deny)
        self.assertEqual(['api'], sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k)))
        self.assertNotEqual(base, admit)
        self.assertNotEqual(admit, deny)

    def test_paired_bootstrap_is_seeded_and_exact(self):
        left = [2.0, 4.0, 8.0]
        right = [1.0, 1.0, 3.0]
        a = analysis.paired('toy', left, right, 200, 123)
        b = analysis.paired('toy', left, right, 200, 123)
        self.assertEqual(3.0, a['delta']['mean'])
        self.assertEqual(3.0, a['delta']['median'])
        self.assertEqual(a, b)

    def test_environment_labels_do_not_leak_gate_state(self):
        old_preload = cost.os.environ.get('LD_PRELOAD')
        old_agent = cost.os.environ.get('WG_AGENT')
        cost.os.environ['LD_PRELOAD'] = '/tmp/untrusted-test-value.so'
        cost.os.environ['WG_AGENT'] = 'test-should-not-leak'
        try:
            clean = cost.clean_env()
            self.assertNotIn('LD_PRELOAD', clean)
            self.assertNotIn('WG_AGENT', clean)
            with tempfile.TemporaryDirectory() as tmp:
                loaded = cost.production_env(Path(tmp))
                self.assertEqual(str(cost.SYMBOL_SO), loaded['LD_PRELOAD'])
                self.assertEqual('B', loaded['WG_AGENT'])
                self.assertNotIn('WG_SYMBOL_TRACE', loaded)
        finally:
            if old_preload is None:
                cost.os.environ.pop('LD_PRELOAD', None)
            else:
                cost.os.environ['LD_PRELOAD'] = old_preload
            if old_agent is None:
                cost.os.environ.pop('WG_AGENT', None)
            else:
                cost.os.environ['WG_AGENT'] = old_agent


if __name__ == '__main__':
    unittest.main()
