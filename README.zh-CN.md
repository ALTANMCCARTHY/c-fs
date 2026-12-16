# C-fs

**面向多 Agent 软件工程的零配合写时强制**

[English README](README.md) · [论文 PDF](paper/formal/main.pdf) · [完整项目树](https://github.com/Ohalajonse/c-fs/releases/tag/v0.66) · [复现说明](ARTIFACT.md)

> **发布状态：** 本仓库是 18 页正式稿对应的代码优先版本。包含全部 511,489 个结果文件的完整冻结项目树（约 1.35 GB）作为 `C-fs_Formal_Project_Tree.zip` 单独发布，见 [ARTIFACT.md](ARTIFACT.md)。预注册的真实 LLM Agent 四臂评估尚未执行，因此没有报告 CIR、Δ、Π、Π_obs、延迟、吞吐或 token 等 Agent 级结果。

## 项目简介

C-fs 是一个无需特权的 Linux 写时强制层，面向共享同一仓库的并行编码 Agent。它通过 `LD_PRELOAD` 拦截 libc 介导的文件写入，把候选字节放入写时复制（COW）shadow，对变更做增量符号级契约差分，并在候选字节替换目标前，把与其他 Agent 活跃租约冲突的覆盖范围内写入以 `EACCES` 拒绝。过期候选返回 `EAGAIN`，避免覆盖更新的提交。结构化拒绝记录是可选的，不参与安全判定。

论文把配合层级分为：

| 层级 | 需要什么 | 对应臂 |
|---|---|---|
| **L0** | 环境强制；不需要任何协调协议 | C |
| **L1** | L0 + 可选的结构化观察 | D |
| **L2** | 自愿采用协调协议（租约、消息、finish gate） | B |

A 臂不做任何中介。主要指标是 **clean-integration rate (CIR)**：最终工作区同时通过编译、任务测试和契约验收的任务运行比例。四臂分解为协议溢价 Π = CIR_B − CIR_A、环境强制残余优势 Δ = CIR_C − CIR_B、观察溢价 Π_obs = CIR_D − CIR_C。

## 证据边界（请先读）

- 本仓库对应的是一篇**写时机制**论文。报告的数字来自真实本地 `LD_PRELOAD` 门禁写入、确定性本地进程 adapter 和公共记录级 replay，不是 LLM 任务结果。
- **预注册的真实 LLM Agent 四臂评估尚未执行。** CIR、Δ、Π、Π_obs、任务级 wall/tail 延迟、吞吐和 token 都被有意留空；`null` 不等于 0。
- **这不是沙箱。** 覆盖范围只包含动态链接、libc 介导的文件操作；raw syscall、静态链接、硬链接别名和直接 `SYS_clone` 会绕过。不要把 C-fs 用作安全边界。
- OCC 保护新提交不被旧 shadow 覆盖，但不做自动合并或修复；`EACCES`（契约冲突）与 `EAGAIN`（过期基线）是不同结果。
- 测量与具体环境相关：本地文件系统、运行时、工具链和 Unix-socket 服务都会影响结果。

## 主要机制结果

- 22 种对抗性契约冲突写法中，20 种被遏制或记录；raw syscall 与硬链接别名仍是绕过边界。
- 在最多 8 个写者的有界重试矩阵中，1,330/1,330 个兼容写者实例完成提交；索引化租约查找扩展到 20,000 条。
- ACK1–ACK5BR 暴露并修复 callable-kind、decorator、嵌套返回、别名和有界暴露等契约错误，分别报告漏拒和误拒。ACK5 正式分母为 528 个非 parse 应拒 / 348 个兼容放行；v0.66 默认路径矩阵新增 492 次写入：192 个计分非 parse 应拒和 228 个兼容放行，另有 60 个 unknown 排除、12 个 parse 失败关闭（观察总数为 204 deny / 288 admit）。
- 各轮单独测量的组件优化：持久 verdict 服务节省 130.44–134.16 ms；memfd 共享引用再节省 10.93–11.46 ms；预打开 append 描述符的审计写入端到端节省 7.856–9.815 ms。它们是不同组件，不能简单相加成一个总加速比。

精确定义、分母、独立审计和限制见论文。

## 目录结构

```text
paper/formal/     18 页正式稿（LaTeX、PDF、图、作图数据、provenance、构建脚本）
experiments/      C 拦截库、pipeline、测试、脚本、配置；不放原始 results
experiments/results/  占位 README；完整结果树在项目树发布归档中
tools/            打包/校验辅助脚本
PATH_MAP.json     论文 Appendix A 的缩写路径到实际目录的映射
READING_LEDGER_20261211.md / RESEARCH_METHODS_AND_DECISIONS_20261211.md
                  阅读与决策记录（附录 A 引用）
```

`experiments/results/` 的 1.2 GB 结果不存进 Git；完整内容在 `C-fs_Formal_Project_Tree.zip` 中，含 `MANIFEST.jsonl` 和项目树 README，见 [ARTIFACT.md](ARTIFACT.md)。本仓库对应 18 页正式稿，不含更早的 97 页工作论文项目。

## 复现（Linux）

机制实验需要 Linux、支持 GNU11 的 C 工具链和 Python 3；不需要 root、Docker、模型凭证或浏览器状态。真实 Agent 四臂评估不在本 artifact 的可执行范围内，也没有完成证据。

项目自带的入口（见 [experiments/README.md](experiments/README.md)）：

```bash
cd experiments
bash scripts/run_local_validation.sh       # 本地机制与 pipeline 验证
python3 -m unittest discover -s tests     # 单元/集成测试
```

论文重编：

```bash
cd paper/formal
./build.sh
```

论文附录 A 的复现顺序是：用记录的 GNU11 参数重建 C 变体；运行聚焦的单元与集成测试；校验原始输出 guard；把选定的冻结矩阵执行到新的结果目录；运行独立磁盘审计器；从保留的汇总重建图；用 `pdflatex` 和 `bibtex` 编译论文。矩阵步骤需要完整的结果树。正式结果目录非空时永不覆盖；缺失 raw 记录或最终 hash 不符会中止进入汇总表。

## 引用

```bibtex
@misc{zhao2026cfs,
  author       = {Zhao, Jiawei},
  title        = {{C-fs}: Zero-Cooperation Write-Time Enforcement for Multi-Agent Software Engineering},
  year         = {2026},
  howpublished = {Preprint},
  note         = {Independent Researcher. Code and artifact: Ohalajonse/c-fs and https://github.com/Ohalajonse/c-fs/releases/tag/v0.66}
}
```

## 许可

- 代码：MIT，见 [LICENSE](LICENSE)。
- 论文、文档与生成的结果数据：CC BY 4.0，见 [LICENSE-CC-BY-4.0.txt](LICENSE-CC-BY-4.0.txt)。
- 第三方组件保留各自许可。ACM 模板文件分别受 LPPL 1.3（已附源文件）和 public domain 约束；见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 联系

Jiawei Zhao，Independent Researcher — 15001328501@163.com。复现问题请在仓库开 issue。
