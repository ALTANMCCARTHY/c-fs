#!/usr/bin/env python3
"""Direct prechecks and explicit lexical boundaries for the ACK4 candidate."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import ast_indirect_return_semantics as matrix  # noqa: E402

BOUNDARIES = [
    ('duplicate-definitions-preserve-order', 'api',
     'def api(flag):\n    def inner(x):\n        return x\n    if flag:\n        def inner(x, y):\n            return x + y\n    return inner\n',
     'def api(flag):\n    if flag:\n        def inner(x, y):\n            return x + y\n    def inner(x):\n        return x\n    return inner\n', 'deny', False),
    ('same-contract-body-only-reorder', 'api',
     'def api(flag):\n    def inner(x):\n        return x\n    if flag:\n        def inner(x):\n            return x + 1\n    return inner\n',
     'def api(flag):\n    if flag:\n        def inner(x):\n            return x + 1\n    def inner(x):\n        return x\n    return inner\n', 'admit', False),
    ('conditional-alias-return-is-projected', 'api',
     'def api(flag):\n    def inner(x):\n        return x\n    alias = inner\n    if flag:\n        return alias\n    return None\n',
     'def api(flag):\n    def inner(x, y):\n        return x + y\n    alias = inner\n    if flag:\n        return alias\n    return None\n', 'deny', False),
    ('grandchild-of-private-child-remains-private', 'api',
     'def api():\n    def child():\n        def grand(x):\n            return x\n        return grand\n    return None\n',
     'def api():\n    def child():\n        def grand(x, y):\n            return x + y\n        return grand\n    return None\n', 'admit', False),
    ('ambiguous-alias-outside-scope', 'api',
     'def api(flag):\n    def inner(x):\n        return x\n    alias = inner\n    if flag:\n        alias = other\n    return alias\n',
     'def api(flag):\n    def inner(x, y):\n        return x + y\n    alias = inner\n    if flag:\n        alias = other\n    return alias\n', 'admit', True),
    ('alias-cycle-outside-scope', 'api',
     'def api():\n    def inner(x):\n        return x\n    first = second\n    second = first\n    return first\n',
     'def api():\n    def inner(x, y):\n        return x + y\n    first = second\n    second = first\n    return first\n', 'admit', True),
    ('dynamic-dict-key-outside-scope', 'api',
     'def api(key):\n    def inner(x):\n        return x\n    return {key: inner}\n',
     'def api(key):\n    def inner(x, y):\n        return x + y\n    return {key: inner}\n', 'admit', True),
    ('call-return-outside-scope', 'api',
     'def api():\n    def inner(x):\n        return x\n    return identity(inner)\n',
     'def api():\n    def inner(x, y):\n        return x + y\n    return identity(inner)\n', 'admit', True),
    ('set-return-outside-scope', 'api',
     'def api():\n    def inner(x):\n        return x\n    return {inner}\n',
     'def api():\n    def inner(x, y):\n        return x + y\n    return {inner}\n', 'admit', True),
    ('parse-error-fails-closed', 'api', 'def api():\n    return 1\n', 'def api(:\n', 'deny', False),
]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(differ, old, new, symbol):
    p = subprocess.run([sys.executable, str(differ), str(old), str(new), symbol],
                       capture_output=True, text=True, timeout=30)
    payload = json.loads(p.stdout.strip().splitlines()[-1])
    return p.returncode, payload, p.stderr


def main():
    rows, boundaries = [], []
    with tempfile.TemporaryDirectory(prefix='ack4-scope-prechecks-') as td:
        tmp = Path(td)
        old, new = tmp / 'old.py', tmp / 'new.py'
        for c in matrix.CASES:
            old.write_text(c['before'], encoding='utf-8')
            new.write_text(c['after'], encoding='utf-8')
            for arm, differ in matrix.ARMS.items():
                expected = ('admit' if c['name'] in matrix.PREDICTED_MISSES[arm]
                            else 'deny' if c['name'] in matrix.PREDICTED_FALSE_REFUSALS[arm]
                            else c['expected'])
                rc, payload, stderr = run(differ, old, new, c['symbol'])
                expected_rc = 2 if c['family'] == 'parse_failure' else 0 if expected == 'admit' else 13
                rows.append({'case': c['name'], 'arm': arm, 'expected': expected,
                             'expected_returncode': expected_rc, 'actual': payload,
                             'returncode': rc, 'stderr': stderr,
                             'passed': payload.get('decision') == expected and rc == expected_rc})
        for name, symbol, before, after, expected, outside in BOUNDARIES:
            old.write_text(before, encoding='utf-8')
            new.write_text(after, encoding='utf-8')
            rc, payload, stderr = run(matrix.ACK4_DIFF, old, new, symbol)
            expected_rc = 2 if name == 'parse-error-fails-closed' else 0 if expected == 'admit' else 13
            boundaries.append({'name': name, 'expected_observation': expected,
                               'outside_supported_semantics': outside,
                               'actual': payload, 'returncode': rc, 'stderr': stderr,
                               'passed': payload.get('decision') == expected and rc == expected_rc})
    report = {
        'schema': 'ack4-direct-prechecks-and-boundaries-v1',
        'matrix_cases': len(matrix.CASES), 'arms': list(matrix.ARMS),
        'matrix_direct_checks': len(rows),
        'matrix_direct_passed': sum(r['passed'] for r in rows),
        'boundary_checks': len(boundaries),
        'boundary_observations_passed': sum(r['passed'] for r in boundaries),
        'status': 'passed' if all(r['passed'] for r in rows + boundaries) else 'failed',
        'ack4_diff_sha256': sha(matrix.ACK4_DIFF),
        'evidence': 'direct AST projection only; not gated writes or real-agent evidence',
        'outside_scope_rule': 'outside-scope admit observations describe absent projection, not semantic compatibility guarantees',
        'matrix_rows': rows, 'boundaries': boundaries,
        'ack4_promoted': False, 'real_agent_results': None,
    }
    out = ROOT / 'results' / 'ast_indirect_return_ack4_scope_checks.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k not in ('matrix_rows', 'boundaries')}, ensure_ascii=False, indent=2))
    if report['status'] != 'passed':
        for row in rows + boundaries:
            if not row['passed']:
                print('MISMATCH', json.dumps(row, ensure_ascii=False))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
