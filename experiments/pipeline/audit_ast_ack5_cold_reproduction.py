#!/usr/bin/env python3
"""Independent disk audit for ACK5 cold-reproduction attempts 01--03."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'results/ast_ack5_cold_reproduction'
ZIP = ROOT / 'results/ast_source_propagation_ack5/ACK5_INTEGRATED_SOURCE.zip'
EXPECTED_ZIP = 'eae7497076413ad96ba39c613badba2ff719de335a160bea87370b921e979ccb'
EXPECTED_ACK5 = 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1'
EXPECTED_STABLE = '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4'
FROZEN = {
    'experiments/cfs/symbol/symbol_diff.py': EXPECTED_STABLE,
    'experiments/cfs/symbol/symbol_diff_ack5.py': EXPECTED_ACK5,
    'experiments/results/ast_source_propagation_ack5/ACK5_INTEGRATED_SOURCE.zip': EXPECTED_ZIP,
    'experiments/results/ast_source_propagation_ack5/PROPAGATION_REPORT.json': '3169f53e8899f35e595ce86a553e5ca194ef2cc013eec584fcc92cb6ee7699f1',
    'experiments/results/ast_source_propagation_ack5/audit.json': '8cfedf37593746ccbdcb97704773fb17a659fabc887c585ab475e053ca1052fc',
    'paper/main.pdf': 'c4aa63a4239cbbcdb006df0603911b464a8465804edef45eb9abb906dd15af61',
    'paper/main.tex': '5e4f8485f736ac736c264aafe9dbdadb3903e6b382a3ddf6d2d51fa585e343e8',
    '论文初稿_零配合多Agent写时协调.md': 'bfd1e5aedbb524586b9b9395e2d3647a017883b59ccd944988239144ac7cafee',
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    audit = {'schema': 'ack5-cold-reproduction-independent-audit-v2', 'checks': {},
             'details': {}, 'attempts': {}, 'status': 'in_progress'}

    def check(scope: str, name: str, condition, detail=None):
        key = scope + ':' + name
        audit['checks'][key] = bool(condition)
        if detail is not None:
            audit['details'][key] = detail

    with zipfile.ZipFile(ZIP) as zf:
        infos = zf.infolist()
        source_manifest = json.loads(zf.read('ACK5_INTEGRATED_SOURCE_MANIFEST.json'))
        crc_ok = zf.testzip() is None
        members_ok = all(hashlib.sha256(zf.read(r['path'])).hexdigest() == r['sha256']
                         for r in source_manifest['files'])
    check('shared', 'source_zip_sha256', sha(ZIP) == EXPECTED_ZIP)
    check('shared', 'source_zip_233_members', len(infos) == 233)
    check('shared', 'source_zip_crc', crc_ok)
    check('shared', 'source_zip_all_member_hashes', members_ok)
    check('shared', 'ack5_not_promoted', sha(ROOT / 'cfs/symbol/symbol_diff.py') == EXPECTED_STABLE)
    check('shared', 'ack5_candidate_unchanged', sha(ROOT / 'cfs/symbol/symbol_diff_ack5.py') == EXPECTED_ACK5)

    for attempt in ('attempt01', 'attempt02', 'attempt03'):
        directory = BASE / attempt
        report = json.loads((directory / 'COLD_REPRODUCTION_REPORT.json').read_text())
        check(attempt, 'terminal_report', report['status'] in ('passed', 'failed'), report['status'])
        check(attempt, 'source_zip_anchor', report['source_zip_sha256'] == EXPECTED_ZIP)
        check(attempt, 'completed_at', bool(report.get('completed_at')))
        check(attempt, 'frozen_anchors_unchanged_in_report', report.get('frozen_anchors_unchanged') is True)
        check(attempt, 'real_agent_results_null', report.get('real_agent_results') is None)
        check(attempt, 'ack5_not_promoted_in_report', report.get('ack5_promoted') is False)
        check(attempt, 'no_new_formal_writes', report.get('new_formal_matrix_writes') == 0)
        audit['attempts'][attempt] = {'status': report['status']}

        if attempt == 'attempt02':
            expected_error = 'RuntimeError: copy hash mismatch experiments/cfs/symbol/symbol_diff.py'
            check(attempt, 'expected_single_tree_identity_collision', report['status'] == 'failed'
                  and report.get('error') == expected_error)
            check(attempt, 'stopped_before_rebuilds', 'c_rebuilds' not in report)
            check(attempt, 'stopped_before_suite', 'suite' not in report)
            check(attempt, 'stopped_before_default_probes', 'default_probes' not in report)
            analysis = json.loads((directory / 'ERROR_ANALYSIS.json').read_text())
            check(attempt, 'error_analysis_hashes', analysis['ack5_default_sha256'] == EXPECTED_ACK5
                  and analysis['stable_default_sha256'] == EXPECTED_STABLE)
            check(attempt, 'error_analysis_not_semantic_regression',
                  analysis['evidence_class'].startswith('orchestration failure'))
            check(attempt, 'runner_snapshot_present', (directory / 'runner_snapshot.py').is_file())
            continue

        cold = Path(report['cold_root'] if attempt == 'attempt01' else report['cold_code_tree'])
        check(attempt, 'default_matches_ack5', report.get('default_matches_ack5') is True)
        check(attempt, 'default_hash_on_disk', sha(cold / 'experiments/cfs/symbol/symbol_diff.py') == EXPECTED_ACK5)
        builds = report.get('c_rebuilds', [])
        check(attempt, 'eight_rebuilds', len(builds) == 8)
        build_ok = len(builds) == 8
        for row in builds:
            source = cold / row['source']
            binary = source.with_suffix('.so')
            data = binary.read_bytes() if binary.exists() else b''
            good = (source.exists() and binary.exists() and sha(source) == row['cold_source_sha256']
                    and sha(binary) == row['cold_binary_sha256'] and row['returncode'] == 0
                    and row['warnings'] == 0
                    and str(cold / 'experiments/cfs/symbol/symbol_diff.py').encode() in data
                    and all(old.encode() not in data for old in row['old_embedded_defaults']))
            build_ok = build_ok and good
        check(attempt, 'all_rebuilt_sources_binaries_and_embedded_defaults', build_ok)

        suite_log = (directory / 'cold-full-suite.log').read_text()
        match = re.search(r'Ran (\d+) tests in ([0-9.]+)s', suite_log)
        expected_tests = 233 if attempt == 'attempt01' else 299
        check(attempt, 'suite_test_count', bool(match) and int(match.group(1)) == expected_tests,
              match.group(1) if match else None)
        check(attempt, 'suite_log_sha256', sha(directory / 'cold-full-suite.log') == report['suite']['log_sha256'])
        check(attempt, 'suite_returncode_reported', ('RETURNCODE ' + str(report['suite']['returncode'])) in suite_log)
        check(attempt, 'original_project_isolation_command', 'unshare' in suite_log and 'mount --bind' in suite_log)

        if attempt == 'attempt01':
            check(attempt, 'expected_source_only_failure', report['status'] == 'failed'
                  and report['self_contained_cold_reproduction_claimed'] is False)
            check(attempt, 'suite_failed_50_errors_1_failure', 'FAILED (failures=1, errors=50)' in suite_log)
            check(attempt, 'suite_not_ok', not re.search(r'^OK$', suite_log, re.M))
            inventory = json.loads((directory / 'FAILURE_INVENTORY.json').read_text())
            names = re.findall(r'^(?:FAIL|ERROR): ([^\n]+)', suite_log, re.M)
            check(attempt, 'failure_inventory_exact_51', inventory['failed_markers'] == 51
                  and inventory['failure_names'] == names and len(inventory['module_marker_counts']) == 16)
            check(attempt, '66_discovered_tests_not_run', inventory['missing_required_tests'] == 66)
            check(attempt, 'runner_snapshot_hash', sha(directory / 'runner_snapshot.py') ==
                  '372cbd45117f4ceec3a2dc4996c7c96bd58072fbdefd51107e2b3e9b42fc2a70')
        else:
            alias = Path(report['frozen_fixture_alias_tree'])
            passed = report['status'] == 'passed'
            check(attempt, 'suite_terminal_consistency', (passed and 'RETURNCODE 0' in suite_log
                  and re.search(r'^OK$', suite_log, re.M) is not None)
                  or (not passed and 'RETURNCODE 0' not in suite_log))
            check(attempt, 'source_only_claim_remains_false', report.get('source_only_self_contained_claimed') is False)
            check(attempt, 'distinct_stable_and_ack5_views',
                  sha(alias / 'experiments/cfs/symbol/symbol_diff.py') == EXPECTED_STABLE
                  and sha(cold / 'experiments/cfs/symbol/symbol_diff.py') == EXPECTED_ACK5)
            check(attempt, 'fixture_alias_marker', (alias / 'FROZEN_FIXTURE_ALIAS_MARKER.json').is_file())
            manifest_path = directory / 'FIXTURE_ALIAS_MANIFEST.jsonl'
            rows = [json.loads(x) for x in manifest_path.read_text().splitlines() if x]
            check(attempt, 'fixture_manifest_count', len(rows) == report['fixture_alias']['files'])
            check(attempt, 'fixture_manifest_bytes', sum(r['bytes'] for r in rows) == report['fixture_alias']['bytes'])
            check(attempt, 'fixture_manifest_sha256', sha(manifest_path) == report['fixture_alias']['manifest_sha256'])
            check(attempt, 'fixture_paths_unique', len({r['path'] for r in rows}) == len(rows))
            mismatches = []
            for row in rows:
                target = alias / row['path']
                if not target.is_file() or target.stat().st_size != row['bytes'] or sha(target) != row['sha256']:
                    mismatches.append(row['path'])
            check(attempt, 'all_fixture_alias_payloads_rehashed_after_suite', not mismatches,
                  {'files': len(rows), 'mismatches': mismatches[:30]})
            symlinks = [str(p) for tree in (cold, alias) for p in tree.rglob('*') if p.is_symlink()]
            check(attempt, 'no_cold_or_alias_symlink_escape', not symlinks, symlinks[:20])
            check(attempt, 'closure_claim_consistent',
                  report.get('two_tree_fixture_closure_cold_reproduction_passed') == passed)

        probes = report.get('default_probes', [])
        check(attempt, 'three_default_probes', len(probes) == 3)
        probe_ok = len(probes) == 3
        for row in probes:
            final_path = cold / 'cold-probes' / row['case'] / 'contract.py'
            probe_ok = probe_ok and row.get('passed') is True and row.get('observed') == row.get('expected')
            probe_ok = probe_ok and row.get('WG_SYMBOL_DIFF_present') is False
            probe_ok = probe_ok and row.get('default_binding_ok') is True
            probe_ok = probe_ok and row.get('default_differ_sha256') == EXPECTED_ACK5
            probe_ok = probe_ok and final_path.is_file() and sha(final_path) == row['final_sha256']
            probe_ok = probe_ok and row.get('before_sha256') != row.get('after_sha256')
            if row['expected'] == 'admit':
                probe_ok = probe_ok and row.get('final_sha256') == row.get('after_sha256')
            else:
                probe_ok = probe_ok and row.get('final_sha256') == row.get('before_sha256')
        check(attempt, 'default_probe_semantics_final_disk_and_binding', probe_ok)
        check(attempt, 'default_probe_log_sha256', sha(directory / 'cold-default-probes.log') ==
              report['default_probe_process']['log_sha256'])
        audit['attempts'][attempt].update(tests_run=report['suite']['tests_run'],
                                         default_probes_passed=report['default_probes_passed'],
                                         cold_root=str(cold))

    # Run before advancing the working-paper anchors.
    for rel, expected in FROZEN.items():
        check('frozen', rel, sha(ROOT.parent / rel) == expected)
    audit['checks_passed'] = sum(audit['checks'].values())
    audit['checks_total'] = len(audit['checks'])
    audit['status'] = 'passed' if all(audit['checks'].values()) else 'failed'
    output = BASE / 'INDEPENDENT_AUDIT.json'
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'status': audit['status'], 'checks_passed': audit['checks_passed'],
                      'checks_total': audit['checks_total'],
                      'failed': [k for k, v in audit['checks'].items() if not v],
                      'output': str(output), 'sha256': sha(output)}, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
