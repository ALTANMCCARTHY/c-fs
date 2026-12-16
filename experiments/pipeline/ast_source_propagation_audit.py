#!/usr/bin/env python3
"""Independent re-read audit for ACK3 isolated default-source propagation."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
OUT = ROOT / 'results' / 'ast_source_propagation_ack3'
FAILED = ROOT / 'results' / 'ast_source_propagation_ack3_failed_01'
STABLE = ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'
ACK3 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack3.py'
FROZEN = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack1.py': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'experiments/cfs/symbol/symbol_diff_ack2.py': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'experiments/cfs/symbol/symbol_diff_ack3.py': '769e9a7bca190944c353424b1f63099d540636589a5650b798ffdc36402a5344',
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
    classification = json.loads((OUT / 'REFERENCE_CLASSIFICATION.json').read_text(encoding='utf-8'))
    failed = json.loads((FAILED / 'PROPAGATION_REPORT.json').read_text(encoding='utf-8'))
    checks = []
    builds = []

    def check(name, passed, **detail):
        checks.append({'name': name, 'passed': bool(passed), **detail})

    check('report-passed', report['status'] == 'passed' and report['full_propagation_completed'] and report['full_campaign_regression_completed'])
    check('reference-inventory', classification['source_files'] == 38 and classification['source_references'] == 56 and len(classification['rows']) == 56)
    check('reference-classification-complete', sum(classification['classification_counts'].values()) == 56
          and classification['classification_counts'] == {'runtime_default_binding': 21, 'frozen_historical_or_definition': 13, 'metadata_binding': 6, 'compiled_default_binding': 16})
    check('reference-sources-frozen', all(sha_file(PROJECT / row['path']) == row['source_sha256'] for row in classification['rows']))
    check('first-failure-preserved', failed['status'] == 'failed' and not failed['full_propagation_completed'])
    for name in ('stable', 'ack3'):
        log = OUT / 'logs' / f'{name}-full-suite.log'
        text = log.read_text(encoding='utf-8')
        suite = report['trees'][name]['suite']
        check(f'{name}-suite-299-ok', suite['passed'] and suite['tests_run'] == 299 and suite['returncode'] == 0
              and re.search(r'Ran 299 tests in [0-9.]+s', text) and re.search(r'^OK$', text, re.MULTILINE)
              and 'FAILED (' not in text and sha_file(log) == suite['log_sha256'])
        check(f'{name}-no-injection', suite['injection'] is None
              and set(suite['environment_removed']) == {'WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'}
              and suite['original_project_mount'].startswith('bind remounted read-only'))
        check(f'{name}-default-probes', len([p for p in report['default_path_probes'] if p['candidate_tree'] == (name == 'ack3')]) == 2
              and report['trees'][name]['default_probes_passed'])
    stable = report['trees']['stable']
    ack3 = report['trees']['ack3']
    check('stable-control-byte-frozen', stable['original_runtime_files_unchanged'] and stable['c_build_count'] == 0
          and stable['default_differ_sha256'] == sha_file(STABLE))
    check('ack3-default-on-disk', not ack3['original_runtime_files_unchanged'] and ack3['default_differ_sha256'] == sha_file(ACK3)
          and ack3['stable_backup_sha256'] == sha_file(STABLE))
    check('eight-c-builds', len(ack3['c_builds']) == ack3['c_build_count'] == 8 and ack3['all_c_builds_passed'])
    check('hash-anchors-explicit', ack3['hash_anchor_propagation']['replacement_count'] == 22
          and len(ack3['hash_anchor_propagation']['changed_files']) == 8)
    for p in report['default_path_probes']:
        expected_binding = p['gate_embedded_tree_default'] and not p['gate_embedded_original_default'] if p['candidate_tree'] else p['gate_embedded_original_default']
        check(f"probe:{p['candidate_tree']}:{p['case']}", p['passed'] and p['observed'] == p['expected']
              and not p['WG_SYMBOL_DIFF_present'] and p['default_binding_ok'] and expected_binding
              and p['release_error'] is None and p['final_sha256'] in (p['before_sha256'], p['after_sha256']))

    zip_path = OUT / 'ACK3_INTEGRATED_SOURCE.zip'
    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        names = zf.namelist()
        manifest = json.loads(zf.read('ACK3_INTEGRATED_SOURCE_MANIFEST.json'))
        rows = manifest['files']
        member_mismatch = [row['path'] for row in rows if sha(zf.read(row['path'])) != row['sha256']]
        check('source-zip-crc', bad is None)
        check('source-zip-manifest-complete', len(names) == len(rows) + 1 and set(names) == {r['path'] for r in rows} | {'ACK3_INTEGRATED_SOURCE_MANIFEST.json'})
        check('source-zip-member-hashes', not member_mismatch, mismatches=member_mismatch)
        check('source-zip-hash', sha_file(zip_path) == ack3['source_zip_sha256'])
        check('source-zip-default-ack3', sha(zf.read('experiments/cfs/symbol/symbol_diff.py')) == sha_file(ACK3))
        for b in ack3['c_builds']:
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
        for changed in ack3['hash_anchor_propagation']['changed_files']:
            check(f"anchor-file:{changed['path']}", sha(zf.read(changed['path'])) == changed['after_sha256']
                  and sha_file(PROJECT / changed['path']) == changed['before_sha256'])
        historical_paths = {row['path'] for row in classification['rows']
                            if row['classification'] == 'frozen_historical_or_definition'}
        historical_paths.update({
            'experiments/pipeline/ast_nested_factory_semantics.py',
            'experiments/pipeline/ast_nested_factory_semantics_audit.py',
            'experiments/pipeline/ast_ack3_compat.py',
            'experiments/pipeline/ast_ack3_scope_checks.py',
            'experiments/pipeline/ast_ack3_core_regression.py',
            'experiments/pipeline/package_ast_nested_factory_semantics.py',
            'experiments/cfs/symbol/symbol_diff_ack1.py',
            'experiments/cfs/symbol/symbol_diff_ack2.py',
            'experiments/cfs/symbol/symbol_diff_ack3.py',
        })
        # The isolated overlay intentionally replaces this one default with ACK3;
        # the dedicated source-zip-default-ack3 check above owns that exception.
        historical_paths.discard('experiments/cfs/symbol/symbol_diff.py')
        historical_mismatches = []
        for rel in sorted(historical_paths):
            original = PROJECT / rel
            if rel in names and original.exists() and sha(zf.read(rel)) != sha_file(original):
                historical_mismatches.append(rel)
        check('historical-sources-byte-frozen-in-zip', not historical_mismatches,
              checked_paths=len(historical_paths), mismatches=historical_mismatches,
              note='explicit historical reproduction files; excluded active ACK4 development files are not misclassified as frozen')
    for name in ('stable', 'ack3'):
        first_log = FAILED / 'logs' / f'{name}-full-suite.log'
        text = first_log.read_text(encoding='utf-8')
        check(f'first-failure-log-{name}', 'Ran 299 tests' in text and 'FAILED (failures=12)' in text)
    check('original-frozen-anchors', all(sha_file(PROJECT / rel) == value for rel, value in FROZEN.items()))
    check('candidate-not-promoted', report['ack3_promoted'] is False)
    check('real-agent-null', report['real_agent_results'] is None)
    audit = {
        'schema': 'ack3-source-propagation-independent-audit-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
        'checks': checks, 'binary_default_reread': builds,
        'source_zip_sha256': sha_file(zip_path), 'source_zip_members': len(rows) + 1,
        'propagation_report_sha256': sha_file(OUT / 'PROPAGATION_REPORT.json'),
        'reference_classification_sha256': sha_file(OUT / 'REFERENCE_CLASSIFICATION.json'),
        'audit_script_sha256': sha_file(Path(__file__)),
        'evidence': 'independent ZIP/member/binary/log/final-hash reread; no repeated 299-test suite or additional gated writes; not real-agent evidence',
        'ack3_promoted': False, 'real_agent_results': None,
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
