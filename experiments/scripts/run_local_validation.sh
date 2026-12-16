#!/usr/bin/env bash
# Run every experiment that does NOT require LLM credentials or Docker.
# Output: experiments/results/LOCAL_VALIDATION.md plus JSON/JSONL artifacts.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PATH:/opt/fnm/node-versions/v22.23.4/installation/bin"
OUT=results
mkdir -p "$OUT"
LOG="$OUT/LOCAL_VALIDATION.md"

{
  echo "# 本地可运行验证（无 LLM 凭证 / 无 Docker）"
  echo
  echo "时间：$(date '+%Y-%m-%d %H:%M:%S %Z')"
  echo "主机：$(uname -a)"
  echo

  echo "## 1. 编译写时门禁"
  gcc -shared -fPIC -o cfs/writegate_lease.so cfs/writegate_lease.c -ldl
  echo "- writegate_lease.so 编译通过"
  echo

  echo "## 2. 单元与集成测试"
  echo '```'
  python3 -m unittest discover -s tests 2>&1 | tail -5
  echo '```'
  echo

  echo "## 3. 三臂 + C-hook 全矩阵（surrogate，2 次重复）"
  rm -rf "$OUT/main"
  python3 -m pipeline.runner --source synthetic --repeats 2 --out "$OUT/main" > "$OUT/main-summary.json"
  python3 - <<'PY'
import json
s = json.load(open('results/main/summary.json'))
print('| 臂 | n | CIR | 95% CI |')
print('|---|---|---|---|')
for a, v in s['per_arm'].items():
    lo, hi = v['ci95']
    print(f"| {a} | {v['n']} | {v['cir']:.3f} | [{lo:.3f}, {hi:.3f}] |")
print()
d = s['delta_cfs_minus_seamlock']
print(f"- Δ(C-fs − Seamlock) = {d['delta']:.3f}，配对 bootstrap CI [{d['ci95'][0]:.3f}, {d['ci95'][1]:.3f}]（n={d['n_pairs']}）")
d2 = s['delta_chook_minus_cfs']
print(f"- Π_obs(C-hook − C-fs) = {d2['delta']:.3f}（n={d2['n_pairs']}）")
PY
  echo
  echo "断言含义：baseline 在契约冲突任务上 CIR=0，门控臂 CIR=1；兼容任务各臂均为 1。这是管线正确性验证，不是真实 Agent 的 CIR。"
  echo

  echo "## 4. 拒绝后无适配（uptake=0）的失效路径"
  rm -rf "$OUT/uptake0"
  python3 -m pipeline.runner --source synthetic --repeats 2 --out "$OUT/uptake0" --uptake 0 > "$OUT/uptake0-summary.json"
  python3 - <<'PY'
import json
s = json.load(open('results/uptake0/summary.json'))
for a, v in s['per_arm'].items():
    print(f"- {a}: CIR={v['cir']:.3f} (n={v['n']})")
PY
  echo
  echo "该组用于验证 H3 的测量通道：拒绝若不被读取/适配，门控臂退化为静默阻塞。"
  echo

  echo "## 5. C-fs 机制扫描（8 场景 + 开销）"
  python3 cfs/sweep.py > "$OUT/cfs_sweep_console.txt"
  cat results/cfs_sweep.md
  echo

  echo "## 6. 端到端演示（契约检测 → 租约 → 门禁 → 合并验收）"
  python3 cfs/coordinator.py > "$OUT/cfs_demo.md" 2>&1 || true
  tail -12 "$OUT/cfs_demo.md"
  echo

  echo "## 7. CooperBench 样本与真实运行前置检查"
  python3 - <<'PY'
import json, os
p = '../agents-compat-matrix/results/task_sample_40.json'
if os.path.exists(p):
    t = json.load(open(p))
    n = len(t) if isinstance(t, list) else len(t.get('tasks', t.get('items', [])))
    print(f'- 冻结样本：{n} 个任务（seed=20261205）')
else:
    print('- 未找到冻结样本')
print(f"- Docker: {os.system('command -v docker >/dev/null 2>&1') == 0}")
keys = [k for k in os.environ if any(x in k.upper() for x in ('ANTHROPIC', 'OPENAI', 'GEMINI', 'MOONSHOT', 'DASHSCOPE'))]
print(f'- LLM 凭证环境变量：{keys if keys else "无"}')
PY
  echo
  echo "真实三臂实验需 LLM 凭证与 Docker/特权运行机，详见 TWO_WEEK_PLAN.md。"
} > "$LOG" 2>&1

cat "$LOG"
