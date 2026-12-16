#!/usr/bin/env python3
"""ACK2 experimental candidate: ACK1 plus syntactic decorator contracts.

Unpromoted result-directory candidate. Exit 0=admit, 13=contract conflict,
2=parse/IO failure. Stable and ACK1 sources are deliberately not modified.
Decorator comparison is a conservative syntactic contract, not a proof of
runtime semantic equivalence.
"""
from __future__ import annotations

import ast
import json
import os
import sys


def read(path: str) -> str:
    if not os.path.exists(path):
        return ''
    with open(path, encoding='utf-8') as f:
        return f.read()


def decorator_contract(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> str:
    return json.dumps([ast.dump(d, include_attributes=False) for d in node.decorator_list])


def callable_contract(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    kind = 'async' if isinstance(node, ast.AsyncFunctionDef) else 'sync'
    return (kind + '|decorators=' + decorator_contract(node) + '|'
            + ast.dump(node.args, include_attributes=False) + '|returns=' + (
                ast.dump(node.returns, include_attributes=False) if node.returns else 'None'))


def contracts(src: str) -> dict[str, str]:
    tree = ast.parse(src or '\n')
    out: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = callable_contract(node)
        elif isinstance(node, ast.ClassDef):
            bases = ','.join(ast.dump(b, include_attributes=False) for b in node.bases)
            methods = {
                m.name: callable_contract(m)
                for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            out[node.name] = (f'class({bases})|decorators={decorator_contract(node)}'
                              f'|methods={methods}')
    return out


def main() -> int:
    if len(sys.argv) != 4:
        print(json.dumps({'decision': 'deny', 'error': 'usage: symbol_diff_ack2.py OLD NEW SYMBOLS'}))
        return 2
    old_path, new_path, symbol_arg = sys.argv[1:]
    leased = {s for s in symbol_arg.split(',') if s and s != '*'}
    try:
        old_src, new_src = read(old_path), read(new_path)
        trace = os.environ.get('WG_SYMBOL_TRACE')
        if trace:
            import hashlib
            with open(trace, 'a', encoding='utf-8') as tf:
                tf.write(json.dumps({'old_path': old_path, 'new_path': new_path,
                                     'old_sha256': hashlib.sha256(old_src.encode()).hexdigest(),
                                     'new_sha256': hashlib.sha256(new_src.encode()).hexdigest(),
                                     'new_preview': new_src[:160]}, ensure_ascii=False) + '\n')
        old, new = contracts(old_src), contracts(new_src)
        changed = sorted(name for name in set(old) | set(new) if old.get(name) != new.get(name))
        conflicts = sorted(leased & set(changed))
        result = {'decision': 'deny' if conflicts else 'admit', 'changed_symbols': changed,
                  'conflicts': conflicts, 'leased_symbols': sorted(leased),
                  'candidate': 'ACK2_ACK1_plus_decorators_unpromoted'}
        print(json.dumps(result, ensure_ascii=False))
        return 13 if conflicts else 0
    except Exception as exc:
        print(json.dumps({'decision': 'deny', 'error': f'{type(exc).__name__}: {exc}',
                          'leased_symbols': sorted(leased),
                          'candidate': 'ACK2_ACK1_plus_decorators_unpromoted'}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    sys.exit(main())
