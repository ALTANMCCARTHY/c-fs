#!/usr/bin/env python3
"""Independent final audit of ACK5 cold-reproduction attempts 04--05 and closure."""
import hashlib
import json
from pathlib import Path
import re
from datetime import datetime, timezone, timedelta

ROOT = Path('/home/user/Doubao/chats/38458499645828354/experiments')
BASE = ROOT / 'results/ast_ack5_cold_reproduction'
COLD = Path('/tmp/ack5-integrated-source-cold-attempt04')
ALIAS = Path('/tmp/ack5-frozen-fixture-alias-attempt03')
ACK5 = 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1'
STABLE = '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4'
FROZEN = {
    'paper/main.pdf': 'c4aa63a4239cbbcdb006df0603911b464a8465804edef45eb9abb906dd15af61',
    'paper/main.tex': '5e4f8485f736ac736c264aafe9dbdadb3903e6b382a3ddf6d2d51fa585e343e8',
    'experiments/results/chinese_draft_v53.md': 'bfd1e5aedbb524586b9b9395e2d3647a017883b59ccd944988239144ac7cafee',
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    audit = {'schema': 'ack5-cold-final-independent-audit-v1',
             'started_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
             'checks': {}, 'real_agent_results': None}
    checks = audit['checks']

    def check(name, condition, detail=None):
        if name in checks:
            raise KeyError(name)
        checks[name] = {'passed': bool(condition), 'detail': detail}

    prior = json.loads((BASE / 'INDEPENDENT_AUDIT.json').read_text())
    check('prior_81_of_81', prior['status'] == 'passed' and prior['checks_passed'] == 81 and prior['checks_total'] == 81)
    recovery = json.loads((BASE / 'attempt05/COLD03_RECOVERY.json').read_text())
    check('cold03_recovery_exact_8_of_8', recovery['status'] == 'passed' and recovery['exact_rebuilds'] == 8
          and all(x['exact_match'] for x in recovery['builds']))

    r4 = json.loads((BASE / 'attempt04/COLD_REPRODUCTION_REPORT.json').read_text())
    log4 = (BASE / 'attempt04/cold-full-suite.log').read_text()
    check('attempt04_full_299_one_failure_preserved', r4['status'] == 'failed' and r4['suite']['tests_run'] == 299
          and r4['suite']['failed_markers'] == 1 and 'FAILED (failures=1)' in log4)
    check('attempt04_log_hash', sha(BASE / 'attempt04/cold-full-suite.log') == r4['suite']['log_sha256'])
    check('attempt04_live_adapter_failure_class', 'infrastructure_error' in log4 and 'verdict_error' in log4)
    targeted = json.loads((BASE / 'attempt04/targeted_recheck/TARGETED_RECHECK.json').read_text())
    check('targeted_recheck_three_of_three', targeted['passed_runs'] == 3
          and targeted['total_runs'] == 3 and len(targeted['runs']) == 3
          and all(row['ok'] for row in targeted['runs']))
    targeted_ok = True
    for row in targeted['runs']:
        log = BASE / ('attempt04/targeted_recheck/recheck-%02d.log' % row['index'])
        text = log.read_text()
        targeted_ok = targeted_ok and row['returncode'] == 0 and 'Ran 1 test' in text and re.search(r'^OK$', text, re.M)
        targeted_ok = targeted_ok and sha(log) == row['log_sha256']
    check('targeted_recheck_raw_logs', targeted_ok)
    check('targeted_does_not_overwrite_attempt04', r4['suite']['failed_markers'] == 1 and targeted['passed_runs'] == 3)

    check('cold04_default_ack5', sha(COLD / 'experiments/cfs/symbol/symbol_diff.py') == ACK5)
    check('original_stable_and_candidate_unchanged', sha(ROOT / 'cfs/symbol/symbol_diff.py') == STABLE
          and sha(ROOT / 'cfs/symbol/symbol_diff_ack5.py') == ACK5)
    builds = r4['c_rebuilds']
    build_ok = len(builds) == 8
    for row in builds:
        source = COLD / row['source']; binary = source.with_suffix('.so')
        data = binary.read_bytes() if binary.exists() else b''
        build_ok = build_ok and source.is_file() and binary.is_file()
        build_ok = build_ok and sha(source) == row['cold_source_sha256'] and sha(binary) == row['cold_binary_sha256']
        build_ok = build_ok and str(COLD / 'experiments/cfs/symbol/symbol_diff.py').encode() in data
        build_ok = build_ok and all(old.encode() not in data for old in row['old_embedded_defaults'])
    check('cold04_eight_rebuilds_and_bindings', build_ok)
    probe_ok = len(r4['default_probes']) == 3 and r4['default_probes_passed'] is True
    for row in r4['default_probes']:
        final = COLD / 'cold-probes' / row['case'] / 'contract.py'
        probe_ok = probe_ok and row['passed'] and row['observed'] == row['expected']
        probe_ok = probe_ok and not row['WG_SYMBOL_DIFF_present'] and row['default_binding_ok']
        probe_ok = probe_ok and row['default_differ_sha256'] == ACK5 and row['before_sha256'] != row['after_sha256']
        probe_ok = probe_ok and final.is_file() and sha(final) == row['final_sha256']
        probe_ok = probe_ok and (row['final_sha256'] == (row['after_sha256'] if row['expected'] == 'admit' else row['before_sha256']))
    check('cold04_three_real_default_write_probes', probe_ok)
    check('cold04_probe_log_hash', sha(BASE / 'attempt04/cold-default-probes.log') == r4['default_probe_process']['log_sha256'])

    manifest = BASE / 'attempt03/FIXTURE_ALIAS_MANIFEST.jsonl'
    rows = [json.loads(x) for x in manifest.read_text().splitlines() if x]
    check('fixture_manifest_identity', len(rows) == 132262 and sum(x['bytes'] for x in rows) == 735086065
          and sha(manifest) == r4['fixture_alias']['manifest_sha256'])
    mismatch = []
    for row in rows:
        path = ALIAS / row['path']
        if not path.is_file() or path.stat().st_size != row['bytes'] or sha(path) != row['sha256']:
            mismatch.append(row['path'])
    check('all_132262_fixture_payloads_rehashed', not mismatch, {'files': len(rows), 'mismatches': mismatch[:20]})
    check('fixture_alias_has_no_symlink', not any(p.is_symlink() for p in ALIAS.rglob('*')))
    links = [p for p in COLD.rglob('*') if p.is_symlink()]
    expected_link = COLD / 'experiments/results/verdict_audit_append'
    declared = r4['declared_fixture_symlinks'][0]
    check('exactly_one_declared_workspace_bridge', len(links) == 1 and links[0] == expected_link
          and declared['path'] == str(expected_link) and str(links[0].readlink()) == declared['target_text'])
    check('suite_namespace_binds_alias_read_only', 'unshare' in log4 and 'mount --bind' in log4
          and 'remount,bind,ro' in log4 and str(ALIAS) in log4)

    copy_failure = json.loads((BASE / 'attempt05/COLD_REPRODUCTION_REPORT.json').read_text())
    check('attempt05_enospc_before_suite_preserved', copy_failure['status'] == 'failed' and 'suite' not in copy_failure
          and 'No space left on device' in copy_failure['error'])
    cleanup = json.loads((BASE / 'attempt05/STAGING_CLEANUP.json').read_text())
    check('cleanup_preserved_original_and_reports', cleanup['original_project_deleted'] is False
          and cleanup['project_reports_deleted'] is False)
    rerun = json.loads((BASE / 'attempt05/RERUN_REPORT.json').read_text())
    log5 = (BASE / 'attempt05/cold-full-suite-rerun.log').read_text()
    match = re.search(r'Ran (\d+) tests in ([0-9.]+)s', log5)
    check('final_rerun_299_ok', rerun['status'] == 'passed' and rerun['suite']['tests_run'] == 299
          and rerun['suite']['returncode'] == 0 and rerun['suite']['failed_markers'] == 0
          and rerun['suite']['ok_marker'] and match and int(match.group(1)) == 299 and re.search(r'^OK$', log5, re.M))
    check('final_rerun_log_hash', sha(BASE / 'attempt05/cold-full-suite-rerun.log') == rerun['suite']['log_sha256'])
    check('final_rerun_isolated_new_process', rerun['new_process_full_suite'] is True and rerun['fresh_tree'] is False
          and 'unshare' in log5 and 'remount,bind,ro' in log5)
    check('final_rerun_reused_verified_builds_and_probes', rerun['attempt04_rebuilds_verified_before_rerun'] is True
          and rerun['default_probe_evidence_reused_not_rerun']['attempt04_probes_passed'] is True
          and rerun['default_probe_evidence_reused_not_rerun']['log_sha256'] == r4['default_probe_process']['log_sha256'])
    check('final_rerun_alias_unchanged', rerun['fixture_alias_pre_mismatches'] == []
          and rerun['fixture_alias_post_mismatches'] == [] and rerun['fixture_alias_unchanged'] is True)
    check('final_rerun_frozen_anchors_unchanged', rerun['frozen_anchors_unchanged'] is True)
    check('final_runner_snapshot', sha(BASE / 'attempt05/full_suite_rerun_runner.py') ==
          sha(ROOT / 'pipeline/ast_ack5_cold_full_suite_rerun.py'))
    check('failures_not_hidden', rerun['attempt04_failure_preserved'] is True and rerun['attempt04_failed_markers'] == 1
          and rerun['attempt05_copy_failure_preserved'] is True and rerun['targeted_recheck_passed'] == '3/3')
    check('closure_scope_exact', rerun['final_cold_reproduction_passed'] is True
          and rerun['source_only_self_contained_claimed'] is False and rerun['ack5_promoted'] is False
          and rerun['new_formal_matrix_writes'] == 0 and rerun['real_agent_results'] is None)
    for rel, expected in FROZEN.items():
        check('pre_paper_' + rel.replace('/', '_'), sha(ROOT.parent / rel) == expected)

    audit['checks_passed'] = sum(x['passed'] for x in checks.values())
    audit['checks_total'] = len(checks)
    audit['status'] = 'passed' if all(x['passed'] for x in checks.values()) else 'failed'
    audit['closure'] = {'two_tree_cold_full_suite_final': '299/299',
                        'source_only_self_contained': False, 'ack5_promoted': False,
                        'real_agent_metrics': None,
                        'qualification': 'fixture/replay/regression closure, not real-Agent evidence'}
    audit['completed_at'] = datetime.now(timezone(timedelta(hours=8))).isoformat()
    out = BASE / 'FINAL_INDEPENDENT_AUDIT.json'
    out.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'status': audit['status'], 'checks_passed': audit['checks_passed'],
                      'checks_total': audit['checks_total'],
                      'failed': [k for k, v in checks.items() if not v['passed']],
                      'output': str(out), 'sha256': sha(out)}, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
