"""Regression tests for full isolated MOA1 propagation evidence."""
from __future__ import annotations
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results' / 'lease_crossowner_propagation'
DEV01 = ROOT / 'results' / 'lease_crossowner_propagation_dev_01'
DEV02 = ROOT / 'results' / 'lease_crossowner_propagation_dev_02'

from pipeline import lease_crossowner_overflow_audit as raw_audit
from pipeline import lease_crossowner_propagation as propagation
from pipeline import persistent_symbol as ps


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def rows(path: Path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


class TestLeaseCrossownerPropagation(unittest.TestCase):
    def test_formal_and_independent_totals(self):
        formal = load(FORMAL / 'validation.json')
        audit = load(FORMAL / 'audit.json')
        self.assertEqual(formal['status'], 'passed')
        self.assertEqual((formal['checks_passed'], formal['checks_total']), (1049, 1049))
        self.assertEqual((audit['checks_passed'], audit['checks_total']), (34, 34))
        self.assertEqual((formal['raw_runs'], formal['main_raw_runs'], formal['performance_raw_runs']), (612, 420, 192))
        self.assertEqual(len(rows(FORMAL / 'runs.jsonl')), 612)

    def test_candidate_exact_outcomes_and_no_errors(self):
        formal = load(FORMAL / 'validation.json')
        self.assertEqual(formal['candidate_main'], {
            'correct_admission': 54, 'true_refusal': 18, 'overflow_refusal': 120,
            'path_refusal': 18, 'rows': 210, 'infrastructure_errors': 0})
        raw = [r for r in rows(FORMAL / 'runs.jsonl') if r['arm'] == 'candidate' and r['matrix'] != 'performance']
        self.assertEqual(len(raw), 210)
        self.assertTrue(all(r['outcome_correct'] and r['reject_semantics_ok'] and
                            r['lease_table_unchanged'] and not r['residual_gate_files'] for r in raw))
        self.assertTrue(all(not r['final_changed'] for r in raw if r['expected'] != 'correct_admission'))

    def test_candidate_patch_build_and_frozen_originals(self):
        formal = load(FORMAL / 'validation.json')
        self.assertFalse(formal['promoted'])
        self.assertEqual(len(formal['candidate_builds']), 6)
        for meta in formal['candidate_builds']:
            original = Path(meta['original_c']).read_text(encoding='utf-8')
            candidate = Path(meta['candidate_c']).read_text(encoding='utf-8')
            self.assertEqual(raw_audit.digest_text(raw_audit.without_lease(original)),
                             raw_audit.digest_text(raw_audit.without_lease(candidate)))
            self.assertEqual(meta['build_returncode'], 0)
            self.assertFalse(meta['promoted'])
            self.assertEqual(propagation.sha256(Path(meta['candidate_so'])), meta['candidate_so_sha256'])
        for item in formal['metadata']['original_hashes'].values():
            self.assertEqual(propagation.sha256(Path(item['path'])), item['sha256'])

    def test_independent_stratified_disk_and_server_evidence(self):
        raw = rows(FORMAL / 'runs.jsonl')
        selected = []
        for variant in propagation.overflow.LEGACY:
            for scenario in propagation.overflow.CORE_SCENARIOS:
                selected.append(next(r for r in raw if r['variant'] == variant and r['arm'] == 'candidate' and
                                     r['matrix'] == 'core' and r['block'] == 0 and r['scenario'] == scenario))
        self.assertEqual(len(selected), 42)
        for row in selected:
            outcome, evidence, rejects, final = raw_audit.disk_evidence(row)
            self.assertEqual(outcome, row['outcome'], row['run_id'])
            self.assertTrue(all(evidence.values()), (row['run_id'], evidence))
            if row['socket_path']:
                events = rows(Path(row['server_events_path']))
                self.assertTrue(all(verdict in events for verdict in row['server_verdicts']))
                if row['expected'] in ('overflow_refusal', 'path_refusal'):
                    self.assertFalse(row['server_ast_invoked'])

    def test_six_semantic_suites_and_concurrency(self):
        formal = load(FORMAL / 'validation.json')
        self.assertEqual(set(formal['semantic']), set(propagation.overflow.LEGACY))
        self.assertEqual(sum(v['concurrent_writers'] for v in formal['semantic'].values()), 144)
        for variant, summary in formal['semantic'].items():
            self.assertTrue(summary['all_checks'], variant)
            self.assertTrue(summary['concurrent_all_checks'], variant)
            self.assertEqual(summary['concurrent_writers'], 24)
            path = Path(summary['validation_path'])
            self.assertEqual(propagation.sha256(path), summary['validation_sha256'])
            self.assertTrue(load(path)['all_checks'], variant)

    def test_paired_timing_and_family_interpretation(self):
        formal = load(FORMAL / 'validation.json')
        self.assertEqual(formal['performance']['bootstrap'], 10000)
        for variant, result in formal['performance']['variants'].items():
            self.assertEqual(result['pairs'], 16, variant)
            self.assertGreater(result['holm']['adjusted_p'], 0.05, variant)
            self.assertEqual(len(result['mean_delta_95ci']), 2)
            self.assertEqual(len(result['median_delta_95ci']), 2)
        self.assertIn('no zero-overhead', formal['performance']['interpretation'])
        self.assertIn('descriptive', formal['performance']['interpretation'])

    def test_failed_and_passed_development_probes_preserved(self):
        dev01, dev02 = load(DEV01 / 'validation.json'), load(DEV02 / 'validation.json')
        self.assertEqual(dev01['status'], 'failed')
        self.assertEqual((dev01['checks_passed'], dev01['checks_total']), (346, 377))
        self.assertEqual(dev01['raw_runs'], 192)
        self.assertTrue((DEV01 / 'driver_snapshot.py').is_file())
        self.assertEqual(dev02['status'], 'passed')
        self.assertEqual((dev02['checks_passed'], dev02['checks_total']), (377, 377))
        audit = load(DEV02 / 'audit.json')
        self.assertEqual((audit['checks_passed'], audit['checks_total']), (34, 34))
        self.assertTrue((DEV02 / 'driver_snapshot.py').is_file())
        self.assertTrue((DEV02 / 'audit_snapshot.py').is_file())

    def test_real_stable_and_socket_candidate_smoke(self):
        candidates = {m['variant']: m for m in load(FORMAL / 'validation.json')['candidate_builds']}
        with tempfile.TemporaryDirectory(dir=ROOT / 'results', prefix='propagation-test-') as tmp:
            root = Path(tmp)
            for variant in ('stable', 'persistent'):
                server = None
                if variant == 'persistent':
                    server = ps.Server(root / 'server', 'smoke')
                    server.start()
                try:
                    for scenario in ('exact-fit-noncontract', 'overflow-tail-conflict'):
                        work = root / variant / scenario
                        work.mkdir(parents=True)
                        record = propagation.execute_write(
                            work, variant=variant, arm='candidate', scenario=scenario, operation='open',
                            gate_path=Path(candidates[variant]['candidate_so']),
                            socket_path=server.socket if server else None,
                            server_events_path=server.events if server else None, profiled=False)
                        self.assertTrue(record['outcome_correct'], (variant, scenario, record))
                        self.assertTrue(record['reject_semantics_ok'], (variant, scenario))
                        self.assertEqual(record['active_symbol_union_chars'],
                                         1023 if scenario == 'exact-fit-noncontract' else 1031)
                finally:
                    if server:
                        server.stop()
        formal = load(FORMAL / 'validation.json')
        self.assertTrue(all(value is None for value in formal['real_agent_results'].values()))
        self.assertIn('no LLM agents', formal['evidence'])


if __name__ == '__main__':
    unittest.main()
