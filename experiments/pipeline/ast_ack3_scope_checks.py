#!/usr/bin/env python3
"""Direct AST projection checks for ACK3 lexical scope and explicit exclusions."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ACK3 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack3.py'

CASES = [
    {
        'name': 'grandchild-of-private-child-remains-private',
        'before': 'def api():\n    def child():\n        def grand(x):\n            return x\n        return grand\n    return None\n',
        'after': 'def api():\n    def child():\n        def grand(x, y):\n            return x + y\n        return grand\n    return None\n',
        'expected': 'admit',
    },
    {
        'name': 'transitive-grandchild-not-projected',
        'before': 'def api():\n    def child():\n        def grand(x):\n            return x\n        return grand\n    return child\n',
        'after': 'def api():\n    def child():\n        def grand(x, y):\n            return x + y\n        return grand\n    return child\n',
        'expected': 'admit',
    },
    {
        'name': 'nested-class-return-does-not-expose-outer-helper',
        'before': 'def api():\n    def inner(x):\n        return x\n    class Local:\n        def f(self):\n            return inner\n    return None\n',
        'after': 'def api():\n    def inner(x, y):\n        return x + y\n    class Local:\n        def f(self):\n            return inner\n    return None\n',
        'expected': 'admit',
    },
    {
        'name': 'aliased-return-explicitly-outside-scope',
        'before': 'def api():\n    def inner(x):\n        return x\n    other = inner\n    return other\n',
        'after': 'def api():\n    def inner(x, y):\n        return x + y\n    other = inner\n    return other\n',
        'expected': 'admit',
    },
    {
        'name': 'container-return-explicitly-outside-scope',
        'before': 'def api():\n    def inner(x):\n        return x\n    return [inner]\n',
        'after': 'def api():\n    def inner(x, y):\n        return x + y\n    return [inner]\n',
        'expected': 'admit',
    },
    {
        'name': 'direct-conditional-return-is-projected',
        'before': 'def api(flag):\n    def inner(x):\n        return x\n    if flag:\n        return inner\n    return None\n',
        'after': 'def api(flag):\n    def inner(x, y):\n        return x + y\n    if flag:\n        return inner\n    return None\n',
        'expected': 'deny',
    },
    {
        'name': 'private-helper-decorator-remains-compatible',
        'before': 'def api():\n    def inner(x):\n        return x\n    return None\n',
        'after': 'def api():\n    @trace\n    def inner(x):\n        return x\n    return None\n',
        'expected': 'admit',
    },
    {
        'name': 'returned-helper-decorator-is-conflict',
        'before': 'def api():\n    def inner(x):\n        return x\n    return inner\n',
        'after': 'def api():\n    @trace\n    def inner(x):\n        return x\n    return inner\n',
        'expected': 'deny',
    },
    {
        'name': 'returned-helper-body-remains-compatible',
        'before': 'def api():\n    def inner(x):\n        return x\n    return inner\n',
        'after': 'def api():\n    def inner(x):\n        return x + 1\n    return inner\n',
        'expected': 'admit',
    },
    {
        'name': 'unleased-returned-helper-does-not-conflict',
        'before': 'def api():\n    def inner(x):\n        return x\n    return inner\n',
        'after': 'def api():\n    def inner(x, y):\n        return x + y\n    return inner\n',
        'expected': 'admit', 'symbol': 'other',
    },
    {
        'name': 'multiple-direct-definitions-preserve-contract-order',
        'before': 'def api(flag):\n    def inner(x):\n        return x\n    if flag:\n        def inner(x, y):\n            return x + y\n    return inner\n',
        'after': 'def api(flag):\n    if flag:\n        def inner(x, y):\n            return x + y\n    def inner(x):\n        return x\n    return inner\n',
        'expected': 'deny',
    },
    {
        'name': 'same-contract-body-only-reorder-remains-compatible',
        'before': 'def api(flag):\n    def inner(x):\n        return x\n    if flag:\n        def inner(x):\n            return x + 1\n    return inner\n',
        'after': 'def api(flag):\n    if flag:\n        def inner(x):\n            return x + 1\n    def inner(x):\n        return x\n    return inner\n',
        'expected': 'admit',
    },
    {
        'name': 'parse-error-fails-closed',
        'before': 'def api():\n    return 1\n', 'after': 'def api(:\n',
        'expected': 'deny', 'returncode': 2,
    },
]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    checks = []
    with tempfile.TemporaryDirectory(prefix='ack3-scope-tests-') as td:
        tmp = Path(td)
        for c in CASES:
            before, after = tmp / 'before.py', tmp / 'after.py'
            before.write_text(c['before'], encoding='utf-8')
            after.write_text(c['after'], encoding='utf-8')
            p = subprocess.run([sys.executable, str(ACK3), str(before), str(after), c.get('symbol', 'api')], capture_output=True, text=True, timeout=30)
            payload = json.loads(p.stdout.strip().splitlines()[-1])
            expected_rc = c.get('returncode', 0 if c['expected'] == 'admit' else 13)
            passed = payload.get('decision') == c['expected'] and p.returncode == expected_rc
            checks.append({'name': c['name'], 'passed': passed, 'expected': c['expected'],
                           'expected_returncode': expected_rc, 'actual': payload,
                           'actual_returncode': p.returncode, 'stderr': p.stderr})
    report = {
        'schema': 'ack3-lexical-scope-direct-checks-v1',
        'checks_total': len(checks), 'checks_passed': sum(c['passed'] for c in checks),
        'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'evidence': 'direct AST projection checks only; not additional gated writes or real-agent evidence',
        'explicit_exclusions': ['transitive returned grandchildren', 'aliased returns', 'container returns', 'arbitrary runtime equivalence'],
        'ack3_diff_sha256': sha(ACK3), 'ack3_promoted': False,
        'real_agent_results': None, 'checks': checks,
    }
    out = ROOT / 'results' / 'ast_nested_factory_ack3_scope_checks.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report['status'] != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
