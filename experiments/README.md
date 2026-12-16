# 实验工程：零配合多 Agent 写时协调

> **Repository note (2026-12-16).** This GitHub repository contains the code, tests,
> scripts, and manuscript. The large `experiments/results/` tree is distributed in the
> complete formal project-tree archive; see `../ARTIFACT.md` and `results/README.md`.
> The rest of this README is the experiment-package documentation from the frozen tree.

本目录是论文的可执行附件。目标是把「机制可行」推进到「四臂对照可投稿」，并保证任何数字都能追到日志。

## 目录

- `cfs/` — 自包含 C-fs 原型（LD_PRELOAD 门禁、租约表、契约检测、合并门禁、端到端演示、8 场景扫描）
- `pipeline/tasks.py` — 任务模型、6 个合成任务、CooperBench 冻结样本加载器
- `pipeline/agents.py` — SurrogateAgent（确定性，无需凭证）与 CliAgent（真实 CLI Agent 适配器）
- `pipeline/arms.py` — baseline / Seamlock / C-fs / C-hook 四臂，同一 merge gate 与记录 schema
- `pipeline/metrics.py` — CIR、Wilson 区间、Δ/Π 的配对 bootstrap（2000 次）
- `pipeline/runner.py` — 运行编排、JSONL 落盘、断点续跑、汇总
- `pipeline/real_runner.py` — 真实 Agent 运行器（需要凭证与任务仓库；失败会记录原因，不伪造成功）
- `tests/` — 机制、runner、统计、准入、协议/观察与来源留痕测试（当前 181 项）
- `provenance/` — 统一来源 registry、两个 v0.28 包全成员 SHA-256 清单、自动审计和人类可读说明
- `pipeline/write_paths.py` — 22 种写入方式的真实覆盖矩阵（含 dirfd、stdio、别名、删除、截断、raw syscall）
- `pipeline/stress.py` — N Agent 并发丢失更新、租约表规模扩展性、TTL 到期（工作集默认 /tmp）
- `pipeline/granularity.py` — 路径级 vs 符号级租约粒度（真实 AST diff，11 场景）
- `scripts/run_local_validation.sh` — 一键跑完所有「无凭证可跑」的实验并生成报告
- `scripts/run_extended_synthetic.sh` — 扩展对抗/压力/粒度实验并生成 EXTENDED_SYNTHETIC.md
- `configs/real_campaign.example.json` — 真实运行配置样例
- `TWO_WEEK_PLAN.md` — 两周执行协议（每日产出、验收、预算、回退）
- `results/` — 全部输出：LOCAL_VALIDATION.md、summary.json、runs.jsonl、cfs_sweep.json/md 等

## 一键复现

```bash
cd experiments
bash scripts/run_local_validation.sh     # 约 2 分钟，无需 LLM 凭证、无需 Docker
python3 -m unittest discover -s tests    # 当前 181 项测试
bash scripts/run_extended_synthetic.sh  # 扩展对抗/压力/粒度实验
```

单独跑三臂矩阵：

```bash
python3 -m pipeline.runner --source synthetic --repeats 2 --out results/main
python3 -m pipeline.runner --source synthetic --repeats 2 --out results/uptake0 --uptake 0
```

协议/观察适配器本地契约（不产生 Agent 指标）：

```bash
python3 -m pipeline.agent_channel_validation
python3 -m unittest tests.test_agent_channel_adapters -v
```

冻结的 record-replay 输出位于 `results/agent_protocol_observation/`，不覆盖原始观察。live 本地进程接入使用独立驱动：

```bash
python3 -m pipeline.agent_channel_live_validation --out results/agent_channel_live_dev_new
python3 -m unittest tests.test_agent_channel_live -v
```

正式 live 输出位于 `results/agent_channel_live/validation.json`，40/40 检查通过。B 使用 `SO_PEERCRED` 绑定的 Unix-socket 协议端点；D 增量跟踪运行中的 WGA1 审计流。D-live 为 3 条曝光、2 条实际读取、2 条行为回执；no-read 对照为 2 条曝光、0 读取、0 行为。正式驱动拒绝覆盖非空目录；开发目录不计入正式结果。上述读取/retry 来自确定性本地 fixture，不是 LLM Agent，真实 CIR/Δ/Π/Π_obs 继续为空。

匹配 live C/D 机制等价与独立磁盘审计：

```bash
python3 -m pipeline.agent_channel_cd_validation --out results/agent_channel_cd_equivalence_dev_new --blocks 12 --seed 20261207
python3 -m pipeline.agent_channel_cd_audit --root results/agent_channel_cd_equivalence_dev_new --out results/agent_channel_cd_equivalence_dev_new/audit.json
python3 -m unittest tests.test_agent_channel_cd -v
```

正式输出位于 `results/agent_channel_cd_equivalence/validation.json`，102/102 检查通过；`audit.json` 为独立磁盘审计，24/24。12 个随机化区组共 36 runs、72 个本地进程、216 条源事件、108 条 verdict/trace，24 次 C/D 配对语义比较零差异。D 累计 72 条观察，D-read 为 24 次实际读取和 24 条行为回执，D-no-read 均为 0。该结果仅覆盖确定性 fixture 的机制等价，不是 Agent 行为或统计等价，真实 CIR/Δ/Π/Π_obs、wall/tail、吞吐和 token 继续为空。

对抗匹配 C/D 机制等价（stale OCC、concurrent close、TTL、verdict-error）：

```bash
python3 -m pipeline.agent_channel_cd_adversarial --out results/agent_channel_cd_adversarial_dev_new --blocks 12 --seed 20261207
python3 -m pipeline.agent_channel_cd_adversarial_audit --root results/agent_channel_cd_adversarial_dev_new --out results/agent_channel_cd_adversarial_dev_new/audit.json
python3 -m unittest tests.test_agent_channel_cd_adversarial -v
```

正式输出 `results/agent_channel_cd_adversarial/`：36 runs、72 个本地进程、288 条源事件、144 条请求/trace、126 条正常 verdict 与 18 条 verdict-error；24 次 C/D 配对零差异，正式检查 126/126，独立磁盘审计 36/36。27 次本地 stale `EAGAIN` 不虚构服务器 AST verdict；TTL 到期 unleased passthrough 不新增 verdict；D-read 的 48 次读取全部 posthoc 且 `no_behavior_change`。首轮 TTL 失败的 36 个原始 runs 保留于 `results/agent_channel_cd_adversarial_failed_01/`，不计正式统计。真实 CIR/Δ/Π/Π_obs、wall/tail、吞吐和 token 继续为空。

租约并发 acquire、fencing、TTL 与崩溃恢复（机制实测）：

```bash
python3 -m pipeline.lease_acquire_race --out results/lease_acquire_race_dev_new --blocks 12 --seed 20261208
python3 -m pipeline.lease_acquire_race_audit --root results/lease_acquire_race_dev_new --out results/lease_acquire_race_dev_new/audit.json
python3 -m unittest tests.test_lease_acquire_race -v
```

正式输出 `results/lease_acquire_race/`：288/288 个同 `(path,owner)` 并发续租 worker 完成、288 个 token 唯一、136/136 正式检查和 42/42 独立磁盘审计通过。冻结旧实现位于 `tests/fixtures/legacy_symbol_lease_table.py`，8×24 对照仅 9/192 完成、183 次 `FileNotFoundError`。修复包含嵌套 mutation 锁、fork 后锁状态重置、唯一临时文件、replace 前后文件/目录 `fsync`，以及 `expected_token` 条件续租/删除和 token 必填 release；fencing 仅限租约表，不是数据写路径 fencing。formal-01 长尾超时现场与首轮 41/42 审计器路径失败均保留且不计正式通过；完整回归 181/181。上述结果不产生真实 Agent 指标。

## 全量数据与来源留痕

```bash
python3 scripts/build_provenance_v29.py
python3 -m unittest tests.test_provenance -v
```

`provenance/SOURCE_REGISTRY.json` 从冻结结果自动抽取 22 条文献、40 个 T1 候选、4 个公共参考执行和 20 条 T2 PR，并登记外部仓库 commit/OID、原始行哈希、大型输入与工具链。`ARTIFACT_MANIFEST.jsonl` 覆盖两个 v0.28 ZIP 的全部 5,955 个普通文件成员，每行含 SHA-256、字节数、CRC32 和证据层级。`PROVENANCE_AUDIT.json` 重读 ZIP 核对无遗漏，五项独立磁盘测试再次复核。严格 T1=3/40、恢复派生=4/40、正式 T1=0/40 分账；URL 登记不额外声称本轮在线可达性，真实 Agent 指标继续为空。

## 当前实测结论（证据等级：机制与管线，不是真实 Agent）

- 8 场景机制扫描：应拒必拒、应放必放，4 条结构化拒绝记录；rename 绕过被拦；TTL 到期放行；非持有者释放无效；重入续租 token 轮换；只读不受影响。
- 端到端演示 7/7 断言通过，含无门禁负对照。
- 写时开销：关闭 7.29 µs、开启 11.28 µs，增加 3.99 µs/次（1.55×），2000 次微基准。
- Surrogate 三臂矩阵（n=12/臂）：baseline CIR=0.500，Seamlock/C-fs/C-hook CIR=1.000；uptake=0 时门控臂全部失败，证明拒绝-适配通道确实被测量。
- 早期 12 项测试覆盖相对路径回归、断点续跑、写入路径、并发、TTL 和粒度；当前含租约并发 acquire/fencing/恢复、协议/观察、live 接入、对抗 C/D 及独立来源留痕的完整回归为 181/181。
- 写入路径覆盖：加固前 14 种写法 3 种绕过（openat dirfd、tee、raw syscall）；加固后 22 种写法仅 2 种绕过（raw syscall、硬链接别名），二者需内核级按 inode 拦截。
- 并发：无门禁 N 个写入丢失 N-1 个更新（N=2..8）；开门禁 0 丢失、N 条拒绝记录。
- 扩展性（tmpfs）：基线 36–39 µs/次，额外开销 18.1 µs（10 租约）→314.8 µs（5000 租约），9.73×；说明全表扫描不可扩展，需索引化租约存储。
- 粒度：路径级误拒 5/5 兼容变更；符号级（AST diff）误拒 0、漏冲突 0。
- TTL=1s：到期前拒绝、1.3s 后放行。

## 尚未完成（阻塞项）

真实三臂 CIR / Δ / Π / Π_obs 需要：至少一家 LLM API 凭证、Docker 或有特权的运行机、CooperBench 镜像。
当前云主机无 Docker、无凭证，故这些单元格在论文中保持空白。凭证到位后按 `TWO_WEEK_PLAN.md` 执行，管线无需改动。
