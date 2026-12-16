#!/usr/bin/env python3
"""契约变更检测：优先用 seamlock diff --json，失败时回退到 Python AST 签名比较。

用法: contract_check.py <before> <after>
输出: JSON {"contract_changed": bool, "symbols": [...], "source": "seamlock"|"ast"}
"""
import ast
import json
import re
import shutil
import subprocess
import sys


def seamlock_check(before, after):
    exe = shutil.which('seamlock')
    if not exe:
        raise RuntimeError('seamlock not found')
    p = subprocess.run([exe, 'diff', '--json', before, after],
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[:200])
    data = json.loads(p.stdout)
    changed = [d for d in data if d.get('kind') == 'contract_changed']
    return {'contract_changed': bool(changed),
            'symbols': [d.get('symbol') for d in changed],
            'source': 'seamlock'}


def _signatures(path):
    src = open(path, encoding='utf-8').read()
    tree = ast.parse(src)
    sigs = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a.arg for a in node.args.args]
            kw = [a.arg for a in node.args.kwonlyargs]
            vararg = node.args.vararg.arg if node.args.vararg else None
            kwarg = node.args.kwarg.arg if node.args.kwarg else None
            key = f'{node.name}({",".join(args)}{",*" if vararg else ""}{",**" if kwarg else ""})'
            if kw:
                key += f'[kw={",".join(kw)}]'
            sigs[node.name] = key
    return sigs


def ast_check(before, after):
    b, a = _signatures(before), _signatures(after)
    changed = [k for k in set(b) | set(a) if b.get(k) != a.get(k)]
    return {'contract_changed': bool(changed), 'symbols': sorted(changed), 'source': 'ast'}


def main():
    before, after = sys.argv[1], sys.argv[2]
    try:
        res = seamlock_check(before, after)
    except Exception:
        res = ast_check(before, after)
    print(json.dumps(res, ensure_ascii=False))
    sys.exit(0 if not res['contract_changed'] else 10)


if __name__ == '__main__':
    main()
