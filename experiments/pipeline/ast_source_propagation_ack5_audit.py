#!/usr/bin/env python3
"""Independent ZIP/log/binary/probe audit for isolated ACK5 propagation."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
OUT = ROOT / 'results/ast_source_propagation_ack5'
FORMAL = ROOT / 'results/ast_ack5_formal/attempt01'
CONTROL = ROOT / 'results/ast_source_propagation_ack3/PROPAGATION_REPORT.json'
STABLE = ROOT / 'cfs/symbol/symbol_diff.py'
ACK5 = ROOT / 'cfs/symbol/symbol_diff_ack5.py'
BOUNDARY = ROOT / 'results/ast_ack5_boundary_probe/BOUNDARY_PLAN.json'
ACK4_PRE = ROOT / 'results/ast_indirect_return_ack4/PREREGISTRATION.json'


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha(path: Path) -> str:
    return sha_bytes(Path(path).read_bytes())


def sha_text(text: str) -> str:
    return sha_bytes(text.encode())


def main() -> int:
    report = json.loads((OUT / 'PROPAGATION_REPORT.json').read_text())
    control = json.loads(CONTROL.read_text())
    formal_summary = json.loads((FORMAL / 'summary.json').read_text())
    formal_audit = json.loads((FORMAL / 'audit.json').read_text())
    checks = []

    def check(name: str, passed: bool, **detail) -> None:
        checks.append({'name': name, 'passed': bool(passed), **detail})

    tree = report['trees']['ack5']
    check('report-passed', report['status'] == 'passed' and report['full_propagation_completed']
          and report['full_campaign_regression_completed'])
    check('candidate-only-no-stable-rerun', set(report['trees']) == {'ack5'})
    reused = report['stable_control_reused']
    check('stable-control-reuse-frozen', reused['suite']['passed'] and reused['suite']['tests_run'] == 299
          and reused['suite_still_frozen'] and sha(CONTROL) == reused['report_sha256']
          and len(reused['default_path_probes']) == 2 and all(p['passed'] for p in reused['default_path_probes'])
          and control['status'] == 'passed' and control['trees']['stable']['suite']['passed'])
    required = report['formal_matrix_required']
    check('formal-prerequisite-bound-and-final', required['formal_results_final'] is True
          and required['real_gated_writes'] == formal_summary['real_gated_writes'] == 1800
          and required['summary_sha256'] == sha(FORMAL / 'summary.json')
          and required['audit_sha256'] == sha(FORMAL / 'audit.json')
          and required['raw_sha256'] == sha(FORMAL / 'runs.jsonl') == formal_summary['raw_sha256']
          and formal_summary['status'] == formal_audit['status'] == 'passed')
    suite_log = OUT / 'logs/ack5-full-suite.log'
    suite_text = suite_log.read_text()
    check('candidate-suite-299-ok', tree['suite']['passed'] and tree['suite']['tests_run'] == 299
          and re.search(r'Ran 299 tests in [0-9.]+s', suite_text)
          and re.search(r'^OK$', suite_text, re.MULTILINE) and 'FAILED (' not in suite_text
          and sha(suite_log) == tree['suite']['log_sha256'])
    check('candidate-suite-no-injection', tree['suite']['injection'] is None
          and set(tree['suite']['environment_removed']) == {'WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'})
    check('candidate-default-on-disk', tree['default_matches_expected']
          and tree['default_differ_sha256'] == sha(ACK5) and tree['stable_backup_sha256'] == sha(STABLE)
          and not tree['original_runtime_files_unchanged'])
    check('eight-c-builds', tree['c_build_count'] == len(tree['c_builds']) == 8 and tree['all_c_builds_passed'])
    check('hash-anchors-explicit', tree['hash_anchor_propagation']['replacement_count'] > 0
          and tree['hash_anchor_propagation']['changed_files'])

    boundary = {c['name']: c for c in json.loads(BOUNDARY.read_text())['cases']}
    old = {c['name']: c for c in json.loads(ACK4_PRE.read_text())['cases']}
    expected = {}
    for name in ('direct-returned-added-parameter', 'direct-returned-body-only',
                 'alias-renamed-same-target', 'aliased-return-added-parameter',
                 'list-return-added-parameter', 'container-return-body-only'):
        expected['old:' + name] = old[name]
    for name in ('constant-key-alias-to-literal', 'constant-key-alias-added-parameter',
                 'repeated-same-target-added-parameter', 'identity-call-body-only',
                 'identity-call-added-parameter', 'set-body-only', 'set-added-parameter',
                 'dynamic-key-added-parameter', 'list-star-tail-added-parameter',
                 'list-star-tail-body-only', 'dict-post-unpack-body-only', 'parse-error-fails-closed'):
        expected['boundary:' + name] = boundary[name]
    check('eighteen-default-probes-present', len(report['default_path_probes']) == 18
          and {p['case'] for p in report['default_path_probes']} == set(expected))
    for p in report['default_path_probes']:
        c = expected[p['case']]
        final_ok = (p['expected'] == 'admit' and p['final_sha256'] == p['after_sha256'] == sha_text(c['after'])) or (
            p['expected'] == 'deny' and p['final_sha256'] == p['before_sha256'] == sha_text(c['before']))
        expected_rc = 2 if c['family'] == 'parse_failure' else 0 if c['expected'] == 'admit' else 13
        check('probe:' + p['case'], p['passed'] and p['observed'] == p['expected'] == c['expected']
              and p['direct_payload'].get('decision') == c['expected']
              and p['direct_returncode'] == expected_rc and final_ok
              and not p['WG_SYMBOL_DIFF_present'] and p['default_binding_ok']
              and p['gate_embedded_tree_default'] and not p['gate_embedded_original_default']
              and p['release_error'] is None)

    zip_path = OUT / 'ACK5_INTEGRATED_SOURCE.zip'
    builds = []
    with zipfile.ZipFile(zip_path) as zf:
        check('source-zip-crc', zf.testzip() is None)
        names = zf.namelist()
        manifest = json.loads(zf.read('ACK5_INTEGRATED_SOURCE_MANIFEST.json'))
        rows = manifest['files']
        check('source-zip-manifest-complete', len(names) == len(rows) + 1
              and set(names) == {r['path'] for r in rows} | {'ACK5_INTEGRATED_SOURCE_MANIFEST.json'})
        check('source-zip-member-hashes', all(sha_bytes(zf.read(r['path'])) == r['sha256'] for r in rows))
        check('source-zip-hash', sha(zip_path) == tree['source_zip_sha256'])
        check('source-zip-default-ack5', sha_bytes(zf.read('experiments/cfs/symbol/symbol_diff.py')) == sha(ACK5))
        for b in tree['c_builds']:
            source, binary = zf.read(b['source']), zf.read(b['binary'])
            match = re.search(rb'"(/[^"]+/experiments/cfs/symbol/symbol_diff\.py)"', source)
            embedded = match.group(1) if match else b''
            passed = (sha_bytes(source) == b['source_sha256'] and sha_bytes(binary) == b['binary_sha256']
                      and b['returncode'] == 0 and b['warnings'] == 0 and embedded and embedded in binary
                      and str(STABLE).encode() not in binary and b['old_default_absent_from_binary']
                      and b['new_default_present_in_binary'])
            builds.append({'source': b['source'], 'binary': b['binary'],
                           'embedded_default': embedded.decode(errors='replace'),
                           'source_sha256': sha_bytes(source), 'binary_sha256': sha_bytes(binary), 'passed': passed})
        check('all-binary-defaults-reread', len(builds) == 8 and all(b['passed'] for b in builds))
        for changed in tree['hash_anchor_propagation']['changed_files']:
            check('anchor-file:' + changed['path'], sha_bytes(zf.read(changed['path'])) == changed['after_sha256']
                  and sha(PROJECT / changed['path']) == changed['before_sha256'])
    check('original-frozen-anchors', report['frozen_anchors_unchanged']
          and all(sha(PROJECT / rel) == h for rel, h in report['frozen_anchors_after'].items()))
    check('candidate-not-promoted', report['ack5_promoted'] is False)
    check('real-agent-null', report['real_agent_results'] is None)
    failed = [c['name'] for c in checks if not c['passed']]
    audit = {
        'schema': 'ack5-source-propagation-independent-audit-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if not failed else 'failed', 'checks_passed': len(checks) - len(failed),
        'checks_total': len(checks), 'failed': failed, 'checks': checks,
        'binary_default_reread': builds, 'source_zip_sha256': sha(zip_path),
        'source_zip_members': len(rows) + 1, 'propagation_report_sha256': sha(OUT / 'PROPAGATION_REPORT.json'),
        'formal_summary_sha256': sha(FORMAL / 'summary.json'), 'formal_audit_sha256': sha(FORMAL / 'audit.json'),
        'control_report_sha256': sha(CONTROL), 'audit_script_sha256': sha(Path(__file__)),
        'new_tests_or_gated_writes_during_audit': 0,
        'evidence': 'independent candidate ZIP/member/binary/log/final-hash reread and frozen stable-control reuse; no repeated tests or gated writes; not real-Agent evidence',
        'ack5_promoted': False, 'real_agent_results': None,
    }
    (OUT / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: v for k, v in audit.items() if k not in ('checks', 'binary_default_reread')}, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
