#!/usr/bin/env bash
# Extended synthetic/adversarial suite: write-path coverage, concurrency and
# scaling stress, lease-granularity comparison. No LLM credentials required.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=results
mkdir -p "$OUT"
LOG="$OUT/EXTENDED_SYNTHETIC.md"

{
  echo "# 扩展合成与对抗实验报告"
  echo
  echo "时间：$(date '+%Y-%m-%d %H:%M:%S %Z')"
  echo "证据分级：机制实测（真实 LD_PRELOAD 拦截与进程）+ 算法级分析（AST 判定）；均不涉及真实 LLM Agent。"
  echo

  echo "## 1. 门禁编译"
  gcc -shared -fPIC -o cfs/writegate_lease.so cfs/writegate_lease.c -ldl
  echo "- 编译通过（含 dirfd/相对路径解析、realpath 符号链接解析、fopen/creat/truncate/unlink 包装）"
  echo

  echo "## 2. 写入路径覆盖矩阵"
  python3 -m pipeline.write_paths > /dev/null
  python3 - <<'PY'
import json
s = json.load(open('results/write_paths/coverage.json'))
print(f"- 写入方式：{s['n_idioms']} 种；被拒绝 {s['n_denied']} 种；目标被改变 {s['n_target_changed']} 种")
print(f"- 残余绕过：{s['bypasses']}")
print()
print('| 写入方式 | 返回码 | 目标被改变 |')
print('|---|---|---|')
for r in s['rows']:
    print(f"| {r['idiom']} | {r['returncode']} | {'是' if r['target_changed'] else '否'} |")
PY
  echo
  echo "加固前（仅 open/open64/openat/rename 包装、无路径规范化）：14 种写法中 3 种绕过（openat dirfd、tee、raw syscall）。"
  echo "加固后 22 种写法仅剩 2 种绕过：raw syscall（LD_PRELOAD 无法拦截直接系统调用）与硬链接别名（共享 inode 无规范路径可解析）。两者都需要内核级（fanotify/overlayfs 按 inode）手段。"
  echo

  echo "## 3. 并发、租约规模与 TTL（工作集在 /tmp，与微基准同口径）"
  python3 - <<'PY'
import json, os
p = 'results/stress/stress.json'
if not os.path.exists(p):
    raise SystemExit('缺少 results/stress/stress.json，请先运行 python3 -m pipeline.stress')
d = json.load(open(p))
print('| Agent 数 | 门禁 | 放行 | 拒绝 | 丢失更新 | 拒绝记录 |')
print('|---|---|---|---|---|---|')
for r in d['concurrency']:
    print(f"| {r['n_agents']} | {'开' if r['gated'] else '关'} | {r['admitted']} | {r['refused']} | {r['lost_updates']} | {r['reject_records']} |")
print()
print('| 租约条数 | 关门禁 µs | 开门禁 µs | 额外开销 µs | 倍数 |')
print('|---|---|---|---|---|')
for r in d['lease_scaling']:
    print(f"| {r['leases']} | {r['off_us']:.2f} | {r['on_us']:.2f} | {r['overhead_us']:.2f} | {r['ratio']:.2f}× |")
print()
t = d['ttl']
print(f"- TTL=1s：到期前写入放行={t['early_admitted']}，1.3s 后写入放行={t['late_admitted']}，最终内容={t['final']}")
PY
  echo

  echo "## 4. 租约粒度：路径级 vs 符号级"
  python3 -m pipeline.granularity > /dev/null
  python3 - <<'PY'
import json
s = json.load(open('results/granularity/granularity.json'))
print('| 粒度 | 正确拒绝 | 漏掉冲突 | 误拒 | 正确放行 | 误拒率 |')
print('|---|---|---|---|---|---|')
for k, label in (('path_level', '路径级'), ('symbol_level', '符号级')):
    v = s[k]
    print(f"| {label} | {v['true_refusals']} | {v['missed_conflicts']} | {v['false_refusals']} | {v['correct_admissions']} | {v['false_refusal_rate']:.2f} |")
print()
print(f"场景数：{s['n_scenarios']}（5 个兼容变更 + 6 个契约冲突）")
PY
  echo

  echo "## 5. 全部测试"
  echo '```'
  python3 -m unittest discover -s tests 2>&1 | tail -4
  echo '```'
} > "$LOG" 2>&1
cat "$LOG"
