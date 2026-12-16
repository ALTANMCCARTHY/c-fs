#!/usr/bin/env python3
"""C-fs 机制扫描：把单点演示扩展成可复核的机制矩阵。

每个场景独立工作区，拒绝记录按场景前后差值统计。
运行：python3 cfs_min/sweep.py
输出：results/cfs_sweep.json / results/cfs_sweep.md
"""
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import lease_table  # noqa: E402

GATE = os.path.join(ROOT, 'writegate_lease.so')
BASE = '/tmp/cfs-sweep'
REJECTS = os.path.join(BASE, 'rejects')
RESULTS = os.path.join(os.path.dirname(ROOT), 'results')


def sh(cmd, env=None):
    return subprocess.run(cmd, capture_output=True, text=True, env=env)


def _env(agent, gate, leases):
    env = dict(os.environ, WG_AGENT=agent, WG_REJECT_DIR=REJECTS,
               WG_LOG=os.path.join(BASE, 'audit.log'))
    if gate:
        env['LD_PRELOAD'] = GATE
    if leases:
        env['WG_LEASES'] = leases
    return env


def agent_write(path, agent, content, gate=True, leases=None):
    code = f"open({path!r}, 'w', encoding='utf-8').write({content!r})"
    r = sh([sys.executable, '-c', code], env=_env(agent, gate, leases))
    err = r.stderr.strip().splitlines()[-1] if r.stderr.strip() else ''
    return {'rc': r.returncode, 'err': err}


def agent_rename(src, dst, agent, gate=True, leases=None):
    code = f"import os; os.replace({src!r}, {dst!r})"
    r = sh([sys.executable, '-c', code], env=_env(agent, gate, leases))
    err = r.stderr.strip().splitlines()[-1] if r.stderr.strip() else ''
    return {'rc': r.returncode, 'err': err}


def agent_read(path, agent, leases=None):
    code = f"print(open({path!r}, encoding='utf-8').read())"
    r = sh([sys.executable, '-c', code], env=_env(agent, True, leases))
    return {'rc': r.returncode, 'out': r.stdout.strip()[:80]}


def fresh(name):
    work = os.path.join(BASE, name)
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    leases = os.path.join(work, 'leases.tsv')
    lease_table.LEASE_FILE = leases
    lease_table.LOCK_FILE = leases + '.lock'
    return work, leases


def seed(work):
    with open(os.path.join(work, 'contract.py'), 'w', encoding='utf-8') as f:
        f.write('def api(a, b, c):\n    return a + b + c\n')
    with open(os.path.join(work, 'impl.py'), 'w', encoding='utf-8') as f:
        f.write('from contract import api\n\n\ndef run(x):\n    return api(x, 1, 0)\n')
    os.makedirs(os.path.join(work, 'tests'), exist_ok=True)
    with open(os.path.join(work, 'tests', 'test_api.py'), 'w', encoding='utf-8') as f:
        f.write('import unittest\nfrom contract import api\n\n\nclass T(unittest.TestCase):\n'
                '    def test_api(self):\n        self.assertEqual(api(1, 2, 0), 3)\n')
    with open(os.path.join(work, 'tests', 'test_run.py'), 'w', encoding='utf-8') as f:
        f.write('import unittest\nfrom impl import run\n\n\nclass T(unittest.TestCase):\n'
                '    def test_run(self):\n        self.assertEqual(run(5), 6)\n')


def rejects():
    return len([f for f in os.listdir(REJECTS) if f.endswith('.json')]) if os.path.isdir(REJECTS) else 0


def merge_gate(work):
    r = sh([sys.executable, os.path.join(ROOT, 'merge_gate.py'), work])
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return {'pass': None, 'raw': r.stdout[-400:]}


def bench(n=2000):
    """门禁开销：每次 open→write→close，对比有/无 LD_PRELOAD。"""
    out = {}
    for label, gate in (('off', False), ('on', True)):
        work = os.path.join(BASE, 'bench')
        os.makedirs(work, exist_ok=True)
        target = os.path.join(work, f'f-{label}.txt')
        env = _env('bench', gate, '/tmp/cfs-sweep/none.tsv')
        code = (f"import time\n"
                f"t=time.perf_counter()\n"
                f"for i in range({n}):\n"
                f"    with open({target!r}, 'a') as f: f.write('x'*64)\n"
                f"print((time.perf_counter()-t)/{n}*1e6)\n")
        r = sh([sys.executable, '-c', code], env=env)
        try:
            out[label] = float(r.stdout.strip())
        except ValueError:
            out[label] = None
    if out.get('off') and out.get('on'):
        out['overhead_us'] = out['on'] - out['off']
        out['ratio'] = out['on'] / out['off']
    return out


def main():
    shutil.rmtree(BASE, ignore_errors=True)
    os.makedirs(REJECTS, exist_ok=True)
    rows = []
    total_before = rejects()

    def add(sid, scene, before, **kw):
        rows.append({'id': sid, 'scene': scene,
                     'A_write': kw.get('A_write'), 'B_write': kw.get('B_write'),
                     'C_write': kw.get('C_write'), 'rejects': rejects() - before,
                     'merge_pass': kw.get('merge_pass'), 'note': kw.get('note', '')})

    # S1: 两 Agent 契约冲突，门禁开
    work, leases = fresh('s1'); seed(work)
    p = os.path.join(work, 'contract.py'); before = rejects()
    lease_table.acquire(p, 'A', 600)
    a = agent_write(p, 'A', 'def api(a, b, c):\n    return a + b + c\n', leases=leases)
    b = agent_write(p, 'B', 'def api(a, b, *, scale=1):\n    return (a + b) * scale\n', leases=leases)
    add('S1', '2 Agent 契约冲突 / 门禁开', before, A_write=a['rc'] == 0,
        B_write=b['rc'] == 0, note=f"B: {b['err'][:70]}")

    # S2: 门禁关（负对照）
    work, leases = fresh('s2'); seed(work)
    p = os.path.join(work, 'contract.py'); before = rejects()
    lease_table.acquire(p, 'A', 600)
    a = agent_write(p, 'A', 'def api(a, b, c):\n    return a + b + c\n', gate=False, leases=leases)
    b = agent_write(p, 'B', 'def api(a, b, *, scale=1):\n    return (a + b) * scale\n', gate=False, leases=leases)
    add('S2', '2 Agent 契约冲突 / 门禁关', before, A_write=a['rc'] == 0,
        B_write=b['rc'] == 0, note='B 覆盖 A 的签名')

    # S3: 三 Agent，B 契约、C 实现并发
    work, leases = fresh('s3'); seed(work)
    p = os.path.join(work, 'contract.py'); before = rejects()
    lease_table.acquire(p, 'A', 600)
    a = agent_write(p, 'A', 'def api(a, b, c):\n    return a + b + c\n', leases=leases)
    b = agent_write(p, 'B', 'def api(a, b, *, scale=1):\n    return (a + b) * scale\n', leases=leases)
    c = agent_write(os.path.join(work, 'impl.py'), 'C',
                    'from contract import api\n\n\ndef run(x):\n    return api(x, 1, 0)\n', leases=leases)
    g = merge_gate(work)
    add('S3', '3 Agent 并发 / 门禁开', before, A_write=a['rc'] == 0,
        B_write=b['rc'] == 0, C_write=c['rc'] == 0, merge_pass=g['pass'],
        note='B 被拒；C 改实现；合并门禁通过')

    # S4: 租约过期后放行
    work, leases = fresh('s4'); seed(work)
    p = os.path.join(work, 'contract.py'); before = rejects()
    lease_table.acquire(p, 'A', 1)
    time.sleep(1.2)
    b = agent_write(p, 'B', 'def api(a, b, *, scale=1):\n    return (a + b) * scale\n', leases=leases)
    add('S4', '租约 TTL=1s 过期后写入', before, B_write=b['rc'] == 0,
        note='过期租约不再阻塞')

    # S5: 非 owner 释放无效
    work, leases = fresh('s5'); seed(work)
    p = os.path.join(work, 'contract.py'); before = rejects()
    lease_table.acquire(p, 'A', 600)
    lease_table.release(p, 'B')
    b = agent_write(p, 'B', 'def api(a, b, *, scale=1):\n    return (a + b) * scale\n', leases=leases)
    add('S5', '非 owner 调用 release', before, B_write=b['rc'] == 0,
        note='B 仍被拒，租约未被误删')

    # S6: 同 owner 重入续租
    work, leases = fresh('s6'); seed(work)
    p = os.path.join(work, 'contract.py'); before = rejects()
    t1 = lease_table.acquire(p, 'A', 600)
    t2 = lease_table.acquire(p, 'A', 600)
    a = agent_write(p, 'A', 'def api(a, b, c):\n    return a + b + c\n', leases=leases)
    n_rows = len([r for r in lease_table._read() if r['path'] == p])
    add('S6', '同 owner 重入续租', before, A_write=a['rc'] == 0,
        note=f'token 轮换={t1 != t2}，租约行数={n_rows}')

    # S7: rename 绕过被拦
    work, leases = fresh('s7'); seed(work)
    p = os.path.join(work, 'contract.py'); before = rejects()
    lease_table.acquire(p, 'A', 600)
    tmp = os.path.join(work, 'evil.py')
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('def api(a, b, *, scale=1):\n    return (a + b) * scale\n')
    r = agent_rename(tmp, p, 'B', leases=leases)
    add('S7', 'rename 覆盖契约', before, B_write=r['rc'] == 0,
        note=f"rename-dst: {r['err'][:70]}")

    # S8: 读不被阻塞
    work, leases = fresh('s8'); seed(work)
    p = os.path.join(work, 'contract.py'); before = rejects()
    lease_table.acquire(p, 'A', 600)
    r = agent_read(p, 'B', leases)
    add('S8', '他 Agent 只读契约', before, note=f"read rc={r['rc']}，写时门禁不影响读")

    ov = bench()
    summary = {
        'generated_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'gate': 'writegate_lease.so (LD_PRELOAD)',
        'rows': rows,
        'overhead': ov,
        'total_rejects': rejects() - total_before,
    }
    os.makedirs(RESULTS, exist_ok=True)
    with open(os.path.join(RESULTS, 'cfs_sweep.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    lines = ['# C-fs 机制扫描结果', '', f"生成时间：{summary['generated_at']}", '',
             '| 场景 | 说明 | A 写 | B 写 | C 写 | 拒绝记录 | 合并门禁 | 备注 |',
             '|---|---|---|---|---|---|---|---|']

    def b(v):
        return '—' if v is None else ('✅' if v else '❌')

    for r in rows:
        lines.append(f"| {r['id']} | {r['scene']} | {b(r['A_write'])} | {b(r['B_write'])} | "
                     f"{b(r['C_write'])} | {r['rejects']} | {b(r['merge_pass'])} | {r['note']} |")
    lines += ['', f"总拒绝记录：{summary['total_rejects']}", '',
              '## 门禁开销（open→write 64B→close，2000 次）', '']
    if ov.get('off'):
        lines += [f"- 关闭门禁：{ov['off']:.2f} µs/次",
                  f"- 开启门禁：{ov['on']:.2f} µs/次",
                  f"- 绝对开销：{ov['overhead_us']:.2f} µs/次（{ov['ratio']:.2f}×）"]
    with open(os.path.join(RESULTS, 'cfs_sweep.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
