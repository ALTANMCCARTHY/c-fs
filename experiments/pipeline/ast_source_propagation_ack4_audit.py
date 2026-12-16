#!/usr/bin/env python3
"""Independent ZIP/log/binary/probe audit for candidate-only ACK4 propagation."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
OUT = ROOT / 'results' / 'ast_source_propagation_ack4'
CONTROL = ROOT / 'results' / 'ast_source_propagation_ack3' / 'PROPAGATION_REPORT.json'
STABLE = ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'
ACK4 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack4.py'
FROZEN = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack1.py': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'experiments/cfs/symbol/symbol_diff_ack2.py': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'experiments/cfs/symbol/symbol_diff_ack3.py': '769e9a7bca190944c353424b1f63099d540636589a5650b798ffdc36402a5344',
    'experiments/cfs/symbol/symbol_diff_ack4.py': '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6',
    'experiments/results/ast_contract_semantics_ack1/runs.jsonl': 'aac301dc1565f75be4cda3e7bc79560ebe0e72d1b38f7e8667288b90d2d08cfc',
    'experiments/results/ast_decorator_semantics_ack2/runs.jsonl': '8cfa12e8c4c149c0d1d763032d9a2a42309dddf71ccfecef3499dfc053f29231',
    'experiments/results/ast_nested_factory_ack3/runs.jsonl': '84b8b1dd998e53c6070dfbc092b86182de4ab5c1255cb8250ae220c331e9672a',
    'paper/main.pdf': '9b685c8f6e3101ca364791381a73e1094f765bcf2a684dbf0904c8f5a76f9d23',
    'paper/main.tex': 'bb354b9793980beaaada30f78354c6c0c16081b61349058e724bc7bb26fd5d53',
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sha_file(path):
    return sha(Path(path).read_bytes())


def main():
    report = json.loads((OUT / 'PROPAGATION_REPORT.json').read_text(encoding='utf-8'))
    control = json.loads(CONTROL.read_text(encoding='utf-8'))
    checks = []
    builds = []

    def check(name, passed, **detail):
        checks.append({'name': name, 'passed': bool(passed), **detail})

    tree = report['trees']['ack4']
    check('report-passed', report['status'] == 'passed' and report['full_propagation_completed'] and report['full_campaign_regression_completed'])
    check('candidate-only-no-stable-rerun', set(report['trees']) == {'ack4'} and 'stable' not in report['trees'])
    reused = report['stable_control_reused']
    check('stable-control-reuse-frozen', reused['suite']['passed'] and reused['suite']['tests_run'] == 299
          and reused['suite_still_frozen'] and sha_file(CONTROL) == reused['report_sha256'])
    check('stable-control-probes-reused', len(reused['default_path_probes']) == 2 and all(p['passed'] for p in reused['default_path_probes']))
    check('stable-control-report-current', control['status'] == 'passed' and control['trees']['stable']['suite']['passed'])
    suite_log = OUT / 'logs' / 'ack4-full-suite.log'
    suite_text = suite_log.read_text(encoding='utf-8')
    check('candidate-suite-299-ok', tree['suite']['passed'] and tree['suite']['tests_run'] == 299
          and re.search(r'Ran 299 tests in [0-9.]+s', suite_text) and re.search(r'^OK$', suite_text, re.MULTILINE)
          and 'FAILED (' not in suite_text and sha_file(suite_log) == tree['suite']['log_sha256'])
    check('candidate-suite-no-injection', tree['suite']['injection'] is None
          and set(tree['suite']['environment_removed']) == {'WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'})
    check('candidate-default-on-disk', tree['default_matches_expected'] and tree['default_differ_sha256'] == sha_file(ACK4)
          and tree['stable_backup_sha256'] == sha_file(STABLE) and not tree['original_runtime_files_unchanged'])
    check('eight-c-builds', tree['c_build_count'] == len(tree['c_builds']) == 8 and tree['all_c_builds_passed'])
    check('hash-anchors-explicit', tree['hash_anchor_propagation']['replacement_count'] == 22
          and len(tree['hash_anchor_propagation']['changed_files']) == 8)
    expected_cases = {'returned-nested-signature': 'deny', 'returned-nested-body-only': 'admit',
                      'equivalent-simple-alias': 'admit', 'alias-nested-signature': 'deny',
                      'list-nested-signature': 'deny', 'list-nested-body-only': 'admit'}
    check('six-default-probes-present', len(report['default_path_probes']) == 6
          and {p['case'] for p in report['default_path_probes']} == set(expected_cases))
    for p in report['default_path_probes']:
        direct = p['direct_payload'].get('decision')
        final_ok = (p['expected'] == 'admit' and p['final_sha256'] == p['after_sha256']) or (p['expected'] == 'deny' and p['final_sha256'] == p['before_sha256'])
        check(f"probe:{p['case']}", p['passed'] and p['observed'] == p['expected'] == expected_cases[p['case']]
              and direct == p['expected'] and final_ok and not p['WG_SYMBOL_DIFF_present']
              and p['default_binding_ok'] and p['gate_embedded_tree_default'] and not p['gate_embedded_original_default']
              and p['release_error'] is None)
    zip_path = OUT / 'ACK4_INTEGRATED_SOURCE.zip'
    with zipfile.ZipFile(zip_path) as zf:
        check('source-zip-crc', zf.testzip() is None)
        names = zf.namelist()
        manifest = json.loads(zf.read('ACK4_INTEGRATED_SOURCE_MANIFEST.json'))
        rows = manifest['files']
        mismatches = [r['path'] for r in rows if sha(zf.read(r['path'])) != r['sha256']]
        check('source-zip-manifest-complete', len(names) == len(rows) + 1
              and set(names) == {r['path'] for r in rows} | {'ACK4_INTEGRATED_SOURCE_MANIFEST.json'})
        check('source-zip-member-hashes', not mismatches, mismatches=mismatches)
        check('source-zip-hash', sha_file(zip_path) == tree['source_zip_sha256'])
        check('source-zip-default-ack4', sha(zf.read('experiments/cfs/symbol/symbol_diff.py')) == sha_file(ACK4))
        for b in tree['c_builds']:
            source = zf.read(b['source'])
            binary = zf.read(b['binary'])
            match = re.search(rb'"(/[^"]+/experiments/cfs/symbol/symbol_diff\.py)"', source)
            embedded = match.group(1) if match else b''
            passed = (sha(source) == b['source_sha256'] and sha(binary) == b['binary_sha256']
                      and b['returncode'] == 0 and b['warnings'] == 0 and embedded
                      and embedded in binary and str(STABLE).encode() not in binary
                      and b['old_default_absent_from_binary'] and b['new_default_present_in_binary'])
            builds.append({'source': b['source'], 'binary': b['binary'], 'embedded_default': embedded.decode(errors='replace'),
                           'source_sha256': sha(source), 'binary_sha256': sha(binary), 'passed': passed})
        check('all-binary-defaults-reread', len(builds) == 8 and all(b['passed'] for b in builds))
        for changed in tree['hash_anchor_propagation']['changed_files']:
            check(f"anchor-file:{changed['path']}", sha(zf.read(changed['path'])) == changed['after_sha256']
                  and sha_file(PROJECT / changed['path']) == changed['before_sha256'])
    check('original-frozen-anchors', all(sha_file(PROJECT / rel) == value for rel, value in FROZEN.items()))
    check('candidate-not-promoted', report['ack4_promoted'] is False)
    check('formal-results-not-assumed', report['formal_matrix_snapshot']['formal_results_final'] is False)
    check('real-agent-null', report['real_agent_results'] is None)
    audit = {
        'schema': 'ack4-source-propagation-independent-audit-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
        'checks': checks, 'binary_default_reread': builds,
        'source_zip_sha256': sha_file(zip_path), 'source_zip_members': len(rows) + 1,
        'propagation_report_sha256': sha_file(OUT / 'PROPAGATION_REPORT.json'),
        'control_report_sha256': sha_file(CONTROL), 'audit_script_sha256': sha_file(Path(__file__)),
        'evidence': 'independent candidate ZIP/member/binary/log/final-hash reread and frozen stable-control reuse; no repeated tests or gated writes; not real-agent evidence',
        'ack4_promoted': False, 'real_agent_results': None,
    }
    (OUT / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in audit.items() if k not in ('checks', 'binary_default_reread')}, ensure_ascii=False, indent=2))
    if audit['status'] != 'passed':
        for c in checks:
            if not c['passed']:
                print('FAILED', json.dumps(c, ensure_ascii=False))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
