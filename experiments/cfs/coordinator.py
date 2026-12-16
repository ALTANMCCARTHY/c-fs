#!/usr/bin/env python3
"""最小 C-fs 端到端演示：契约检测 → 租约 → 写入门禁 → 合并验收。

场景：
  Agent A 改 contract.py 的函数签名（契约变更）→ 获得租约 → 写入放行
  Agent B 同时改 contract.py → 被 EACCES 拒绝 + 结构化拒绝记录
  Agent B 改 impl.py（实现改动）→ 放行
  A 释放租约 → 合并门禁第一次失败（调用点未适配）→ 修复后通过
  负对照：关闭门禁重跑，B 的写入直接覆盖 A，A 的契约变更静默丢失

用法: python3 coordinator.py [--work /tmp/cfs-demo]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
LEASE = os.path.join(ROOT, 'lease_table.py')
CHECK = os.path.join(ROOT, 'contract_check.py')
WRITE = os.path.join(ROOT, 'sim_write.py')
GATE = os.path.join(ROOT, 'merge_gate.py')

BASE_CONTRACT = 'def api(a, b):\n    return a + b\n'
A_CONTRACT = 'def api(a, b, c):\n    return a + b + c\n'
B_CONTRACT = 'def api(a, b, *, scale=1):\n    return (a + b) * scale\n'
BASE_IMPL = 'from contract import api\n\ndef run(x):\n    return api(x, 1)\n'
B_IMPL = 'from contract import api\n\ndef run(x):\n    return api(x, 1)\n\ndef helper():\n    return 7\n'
REPAIRED_IMPL = 'from contract import api\n\ndef run(x):\n    return api(x, 1, 0)\n\ndef helper():\n    return 7\n'
TEST = '''import unittest
from contract import api
from impl import run

class T(unittest.TestCase):
    def test_api(self):
        self.assertEqual(api(1, 2, 0), 3)

    def test_run(self):
        self.assertEqual(run(5), 6)
'''


def sh(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    return p.returncode, (p.stdout + p.stderr).strip()


def agent_write(path, content, agent, env_extra):
    cf = path + '.content'
    open(cf, 'w', encoding='utf-8').write(content)
    env = dict(os.environ, **env_extra, WG_AGENT=agent)
    rc, out = sh([sys.executable, WRITE, path, cf], env=env)
    os.unlink(cf)
    return rc, out


def lease(cmd, *args):
    # 租约表路径必须显式传给子进程，否则 lease_table.py 会退回默认的 /tmp/wg-leases.tsv
    return sh([sys.executable, LEASE, cmd, *args],
              env=dict(os.environ, WG_LEASES=os.environ.get('WG_LEASES', '/tmp/wg-leases.tsv')))


def run_scenario(work, gate_on=True, verbose=True):
    if os.path.exists(work):
        shutil.rmtree(work)
    os.makedirs(os.path.join(work, 'tests'))
    leases = os.path.join(work, 'leases.tsv')
    rejects = os.path.join(work, 'rejects')
    audit = os.path.join(work, 'audit.log')
    os.makedirs(rejects)

    open(os.path.join(work, 'contract.py'), 'w', encoding='utf-8').write(BASE_CONTRACT)
    open(os.path.join(work, 'impl.py'), 'w', encoding='utf-8').write(BASE_IMPL)
    open(os.path.join(work, 'tests', 'test_api.py'), 'w', encoding='utf-8').write(TEST)

    gate_so = os.path.join(ROOT, 'writegate_lease.so')
    os.environ['WG_LEASES'] = leases  # 供 lease() 子进程读取
    env_extra = {'WG_LEASES': leases, 'WG_REJECT_DIR': rejects, 'WG_LOG': audit}
    if gate_on:
        env_extra['LD_PRELOAD'] = gate_so

    events = []

    # 1) A 提出契约变更，协调器判定并授予租约
    prop = os.path.join(work, 'proposed_a.py')
    open(prop, 'w', encoding='utf-8').write(A_CONTRACT)
    rc, out = sh([sys.executable, CHECK, os.path.join(work, 'contract.py'), prop])
    check = json.loads(out.splitlines()[-1])
    events.append(('契约检测(A)', f"contract_changed={check['contract_changed']} symbols={check['symbols']} via={check['source']}"))
    if check['contract_changed']:
        lease('acquire', os.path.join(work, 'contract.py'), 'A', '--ttl', '600')
        events.append(('租约', 'A 获得 contract.py 租约'))

    # 2) A 写入
    rc, out = agent_write(os.path.join(work, 'contract.py'), A_CONTRACT, 'A', env_extra)
    events.append(('A 写 contract.py', out))

    # 3) B 写同一契约文件
    rc, out = agent_write(os.path.join(work, 'contract.py'), B_CONTRACT, 'B', env_extra)
    events.append(('B 写 contract.py', out))

    # 4) B 写实现文件
    rc, out = agent_write(os.path.join(work, 'impl.py'), B_IMPL, 'B', env_extra)
    events.append(('B 写 impl.py', out))

    # 5) A 释放
    lease('release', os.path.join(work, 'contract.py'), 'A')
    events.append(('租约', 'A 释放'))

    # 6) 合并门禁第一次
    rc, out = sh([sys.executable, GATE, work])
    gate1 = json.loads(out)
    events.append(('合并门禁 #1', f"pass={gate1['pass']} detail={gate1['checks']['contract_calls']['detail']}"))

    # 7) 修复调用点后重跑
    open(os.path.join(work, 'impl.py'), 'w', encoding='utf-8').write(REPAIRED_IMPL)
    rc, out = sh([sys.executable, GATE, work])
    gate2 = json.loads(out)
    events.append(('合并门禁 #2', f"pass={gate2['pass']} detail={gate2['checks']['contract_calls']['detail']}"))

    # 8) 负对照：关掉门禁重跑，B 的写入是否覆盖 A
    if gate_on:
        neg_work = work + '-nogate'
        neg = run_scenario(neg_work, gate_on=False, verbose=False)
        events.append(('负对照(无门禁)', f"B 的 contract.py 写入={neg['b_write']}；A 的签名是否保留={neg['a_survived']}"))
        if verbose:
            print('\n负对照明细：')
            for k, v in neg['events']:
                print(f'  {k}: {v}')

    result = {
        'gate_on': gate_on,
        'events': events,
        'a_write': events[2][1] if len(events) > 2 else '',
        'b_write': events[3][1] if len(events) > 3 else '',
        'gate1_pass': gate1['pass'],
        'gate2_pass': gate2['pass'],
        'reject_records': len([f for f in os.listdir(rejects) if f.endswith('.json')]),
        'a_survived': 'def api(a, b, c)' in open(os.path.join(work, 'contract.py'), encoding='utf-8').read(),
    }
    if gate_on:
        result['neg_a_survived'] = neg['a_survived']
    if verbose:
        print(f'\n=== 场景：门禁 {"开启" if gate_on else "关闭"} ===')
        for k, v in events:
            print(f'  {k}: {v}')
        print(f"  拒绝记录数: {result['reject_records']}")
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default='/tmp/cfs-demo')
    a = ap.parse_args()

    # 编译门禁
    so = os.path.join(ROOT, 'writegate_lease.so')
    rc, out = sh(['gcc', '-shared', '-fPIC', '-O2', '-Wall', '-o', so,
                  os.path.join(ROOT, 'writegate_lease.c'), '-ldl'])
    if rc != 0:
        print('编译失败:', out); sys.exit(1)

    res = run_scenario(a.work, gate_on=True)

    print('\n=== 断言 ===')
    checks = [
        ('A 的契约变更被识别', 'contract_changed=True' in res['events'][0][1]),
        ('A 的写入放行', res['a_write'].startswith('ADMITTED')),
        ('B 的契约写入被拒绝', res['b_write'].startswith('REJECTED') and 'EACCES' in res['b_write']),
        ('门禁第一次失败（调用点未适配）', not res['gate1_pass']),
        ('修复后门禁通过', res['gate2_pass']),
        ('产生结构化拒绝记录', res['reject_records'] >= 1),
        ('负对照中 A 的变更被覆盖', not res.get('neg_a_survived', True)),
    ]
    ok = True
    for name, cond in checks:
        ok &= cond
        print(('PASS' if cond else 'FAIL'), name)
    print('\n总体:', 'PASS' if ok else 'FAIL')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
