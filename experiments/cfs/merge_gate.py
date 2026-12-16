#!/usr/bin/env python3
"""合并门禁：编译 + 测试 + 契约验收（调用点适配检查）。"""
import compileall
import io
import json
import os
import re
import subprocess
import sys
import tempfile


def compile_check(ws):
    ok = compileall.compile_dir(ws, quiet=2, force=True)
    return {'pass': bool(ok), 'detail': 'compileall ok' if ok else 'compileall failed'}


def test_check(ws):
    env = dict(os.environ, PYTHONPATH=ws)
    p = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', os.path.join(ws, 'tests'), '-v'],
                       capture_output=True, text=True, env=env, cwd=ws, timeout=120)
    tail = (p.stdout + '\n' + p.stderr).strip().splitlines()[-6:]
    return {'pass': p.returncode == 0, 'detail': '\n'.join(tail)}


def contract_call_check(ws, contract_file='contract.py'):
    """检查 impl.py 中对 contract.api 的调用是否适配了新签名。"""
    impl = os.path.join(ws, 'impl.py')
    con = os.path.join(ws, contract_file)
    if not (os.path.exists(impl) and os.path.exists(con)):
        return {'pass': True, 'detail': 'no contract/impl pair'}
    src = open(impl, encoding='utf-8').read()
    csrc = open(con, encoding='utf-8').read()
    m = re.search(r'def\s+api\s*\(([^)]*)\)', csrc)
    if not m:
        return {'pass': True, 'detail': 'no api signature'}
    params = [p.strip() for p in m.group(1).split(',') if p.strip()]
    required = [p for p in params if '=' not in p and not p.startswith('*')]
    calls = re.findall(r'api\s*\(([^)]*)\)', src)
    bad = []
    for c in calls:
        n = len([x for x in c.split(',') if x.strip()])
        if n < len(required):
            bad.append(f'api({c}) needs {len(required)} args, got {n}')
    return {'pass': not bad, 'detail': '; '.join(bad) if bad else 'call sites adapted'}


def main():
    ws = os.path.abspath(sys.argv[1])
    checks = {'compile': compile_check(ws), 'tests': test_check(ws), 'contract_calls': contract_call_check(ws)}
    passed = all(c['pass'] for c in checks.values())
    print(json.dumps({'pass': passed, 'checks': checks}, ensure_ascii=False, indent=2))
    sys.exit(0 if passed else 1)


if __name__ == '__main__':
    main()
