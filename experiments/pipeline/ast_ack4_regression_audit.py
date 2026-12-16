#!/usr/bin/env python3
"""Independent re-read of ACK4 core and full campaign regressions."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / 'results'
LOGS = ROOT / 'campaign' / 'logs'
EXPECTED = {
    'symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'symbol_diff_ack1.py': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'symbol_diff_ack2.py': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'symbol_diff_ack3.py': '769e9a7bca190944c353424b1f63099d540636589a5650b798ffdc36402a5344',
    'symbol_diff_ack4.py': '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6',
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    core_path = RESULTS / 'ast_indirect_return_ack4_core_regression.json'
    full_path = RESULTS / 'ast_indirect_return_ack4_full_regression.json'
    first_log = LOGS / 'ast-ack4-full-regression-01.log'
    core_log = LOGS / 'ast-ack4-core-regression-01.log'
    second_log = LOGS / 'ast-ack4-regression-02.log'
    core = json.loads(core_path.read_text(encoding='utf-8'))
    full = json.loads(full_path.read_text(encoding='utf-8'))
    first = first_log.read_text(encoding='utf-8')
    core_text = core_log.read_text(encoding='utf-8')
    second = second_log.read_text(encoding='utf-8')
    test_log = Path(full['test_log'])
    test_text = test_log.read_text(encoding='utf-8')
    checks = []

    def check(name, passed, **detail):
        checks.append({'name': name, 'passed': bool(passed), **detail})

    check('core-11-passed', core['passed'] and core['tests_run'] == 11 and core['failures'] == core['errors'] == core['skipped'] == 0)
    check('core-log-11-ok', 'Ran 11 tests' in core_text and re.search(r'^OK$', core_text, re.MULTILINE))
    check('initial-import-failure-preserved', "ImportError: cannot import name 'overflow'" in first and 'Traceback (most recent call last)' in first)
    check('core-source-hashes', all(core[f'{arm}_diff_sha256'] == EXPECTED[f'symbol_diff{suffix}.py']
                                    for arm, suffix in [('stable', ''), ('ack1', '_ack1'), ('ack2', '_ack2'), ('ack3', '_ack3'), ('ack4', '_ack4')]))
    check('full-299-passed', full['passed'] and full['tests_run'] == 299 and full['failures'] == full['errors'] == full['skipped'] == 0)
    check('full-test-log-299-ok', re.search(r'Ran 299 tests in [0-9.]+s', test_text) and re.search(r'^OK$', test_text, re.MULTILINE)
          and 'FAILED (' not in test_text and sha(test_log) == full['test_log_sha256'])
    check('corrected-run-log-present', '"tests_run": 299' in second and '"passed": true' in second and 'ImportError' not in second)
    check('full-injection-is-ack4', full['injection']['symbol_gate.SYMBOL_DIFF'].endswith('/symbol_diff_ack4.py')
          and full['injection']['WG_SYMBOL_DIFF'].endswith('/symbol_diff_ack4.py')
          and full['injection']['write_paths.CFS_DIR'].startswith('/tmp/ack4-full-regression-'))
    check('temporary-cfs-removed', not Path(full['injection']['write_paths.CFS_DIR']).exists())
    check('frozen-sources-unchanged', full['frozen_sources_unchanged'] and full['frozen_source_hashes_before'] == full['frozen_source_hashes_after'])
    check('actual-source-hashes', all(sha(ROOT / 'cfs' / 'symbol' / name) == digest for name, digest in EXPECTED.items()))
    check('stable-default-not-promoted', full['on_disk_default_symbol_diff'].endswith('/symbol_diff.py')
          and sha(ROOT / 'cfs' / 'symbol' / 'symbol_diff.py') == EXPECTED['symbol_diff.py'])
    check('regression-not-source-propagation', full['full_campaign_regression_completed'] and not full['ack4_full_source_propagation_completed'])
    check('no-candidate-promoted', not any(full[f'{arm}_promoted'] for arm in ('ack1', 'ack2', 'ack3', 'ack4')))
    check('real-agent-null', core['real_agent_results'] is None and full['real_agent_results'] is None)
    report = {
        'schema': 'ack4-regression-independent-audit-v1',
        'generated_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks), 'checks': checks,
        'core_report_sha256': sha(core_path), 'full_report_sha256': sha(full_path),
        'full_test_log_sha256': sha(test_log), 'initial_failure_log_sha256': sha(first_log),
        'core_campaign_log_sha256': sha(core_log), 'corrected_campaign_log_sha256': sha(second_log), 'audit_script_sha256': sha(Path(__file__)),
        'evidence': 'independent report/log/source reread; no repeated tests; not source propagation or real-agent evidence',
        'real_agent_results': None,
    }
    out = RESULTS / 'ast_indirect_return_ack4_regression_audit.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report['status'] != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
