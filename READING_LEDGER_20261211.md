# 阅读、引用与执行资料总账

日期：2026-12-11。本文是“读过什么、用过什么、资料在哪里”的可核验索引。

**访问等级必须分开：**本地快照、实际执行、元数据核对和背景引用不是同一件事。列入 BibTeX 不等于全文逐字精读；URL 留痕不等于当前在线可达；公共 PR replay 不等于真实 Agent 执行。完整字节以全量归档 manifest 为准。

## 1. 最终论文的 22 条参考文献

| Bib key | 文献 | 年份 | 本文用途 | 已保存／执行到什么程度 | 来源 |
|---|---|---:|---|---|---|
| `kung1981optimistic` | On Optimistic Methods for Concurrency Control | 1981 | OCC 原始机制来源 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://doi.org/10.1145/319566.319567 |
| `thomson2012calvin` | Calvin: Fast Distributed Transactions for Partitioned Database Systems | 2012 | 确定性事务对照 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://doi.org/10.1145/2213836.2213838 |
| `shapiro2011crdt` | Conflict-Free Replicated Data Types | 2011 | CRDT 收敛概念 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://doi.org/10.1007/978-3-642-24550-3_29 |
| `apel2011semistructured` | Semistructured Merge: Rethinking Merge in Revision Control Systems | 2011 | 半结构化合并对照 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://doi.org/10.1145/2025113.2025141 |
| `lessenich2015jdime` | Balancing Precision and Performance in Structured Merge | 2015 | 结构化合并精度／性能对照 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://doi.org/10.1007/s10515-014-0151-5 |
| `jimenez2024swebench` | SWE-bench: Can Language Models Resolve Real-World GitHub Issues? | 2024 | 真实 GitHub 任务评测背景 | 书目与官方 proceedings 核验材料；用于评测背景 | https://openreview.net/forum?id=VTF8yNQM66 |
| `khatua2026cooperbench` | CooperBench: Why Coding Agents Cannot be Your Teammates Yet | 2026 | 协作任务集、feature 对与评测入口 | 本地源码、652 组合枚举、40 任务抽样与专门笔记；未跑真实 Agent | https://arxiv.org/abs/2601.13295 |
| `pugachev2025codecrdt` | CodeCRDT: Observation-Driven Coordination for Multi-Agent LLM Code Generation | 2025 | 观察配合与“收敛不等于集成正确”对照 | 论文侦察笔记与限定引用；不声称保存全文 | https://arxiv.org/abs/2510.18893 |
| `ogenrwot2026agenticflict` | AgenticFlict: A Large-Scale Dataset of Merge Conflicts in AI Coding Agent Pull Requests on GitHub | 2026 | 公共 Agent PR 冲突数据与 record-level replay | 官方仓库、Zenodo 压缩包、142,652 行原表和 20 条公共 PR replay | https://arxiv.org/abs/2604.03551 |
| `xu2026agentprs` | AI Agent Pull Requests on GitHub: Frequency, Structure, and Merge Conflict Rates | 2026 | Agent PR 结构与冲突率背景 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://arxiv.org/abs/2607.04697 |
| `seamlock2026` | Seamlock: Contract-Aware Coordination Hooks for Coding Agents | 2026 | 本地安装、源码侦察与 protocol-only 对照边界 | 本地源码、版本记录、安装执行与专门笔记 | https://github.com/lucas-rus/seamlock |
| `wu2023autogen` | AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation | 2023 | 多 Agent 框架背景 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://arxiv.org/abs/2308.08155 |
| `li2023camel` | CAMEL: Communicative Agents for “Mind” Exploration of Large Language Model Society | 2023 | 多 Agent 框架背景 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://arxiv.org/abs/2303.17760 |
| `posix2018` | POSIX.1-2017: System Interfaces for open, openat and rename | 2018 | open/openat/rename 接口边界 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://pubs.opengroup.org/onlinepubs/9699919799/ |
| `ldso2024` | ld.so(8): Dynamic Linker Interposition via LD_PRELOAD | 2026 | LD_PRELOAD 能力与直接 syscall 边界 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://man7.org/linux/man-pages/man8/ld.so.8.html |
| `gray1993transaction` | Transaction Processing: Concepts and Techniques | 1993 | 事务与恢复背景 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://dl.acm.org/doi/book/10.5555/573304 |
| `mens2002survey` | A State-of-the-Art Survey on Software Merging | 2002 | 软件合并分类与边界 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://doi.org/10.1109/TSE.2002.1000449 |
| `brun2011proactive` | Proactive Detection of Collaboration Conflicts | 2011 | 主动冲突检测最近邻 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://doi.org/10.1145/2025113.2025139 |
| `shen2019intellimerge` | IntelliMerge: A Refactoring-Aware Software Merging Technique | 2019 | 重构感知合并对照 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://doi.org/10.1145/3360596 |
| `ellis1989groupware` | Concurrency Control in Groupware Systems | 1989 | 协同编辑与操作语义背景 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://doi.org/10.1145/66926.66963 |
| `saito2005optimistic` | Optimistic Replication | 2005 | 乐观复制与冲突检测背景 | 书目／来源核对与限定引用；本地是否保存全文以来源注册表和快照为准 | https://doi.org/10.1145/1057977.1057980 |
| `kassis2026scientificagentskills` | Scientific Agent Skills: A Library of Procedural Knowledge for Research Agents | 2026 | 科学绘图、来源保存和导出审计方法 | arXiv v2 元数据快照及 36 个图件元数据审计 | https://arxiv.org/abs/2609.00065 |

书目文件：`paper/references.bib`；共解析 22 条。同步回执：`paper/submission/working_bibliography_v61/SYNC_REPORT.json`。

书目核对记录：`experiments/campaign/literature_audit.md`；完整来源注册表：`experiments/provenance/SOURCE_REGISTRY.json`。

## 2. 本地源码、原始数据与执行型资料

| 资料 | 本地路径 | 版本／规模 | 实际用途与边界 |
|---|---|---|---|
| Seamlock | `agents-compat-matrix/external/seamlock` | commit `1497bb06d27b5366456e9dd4c65b593740ffe548`；本地侦察版本 0.3.4 | 阅读 README／源码、安装与契约 diff 探针；只支撑对照边界，未执行真实 Agent |
| CooperBench | `agents-compat-matrix/external/CooperBench` | commit `63b9d44d9f39a02fccf5bf0052db48a917a011fd`；652 个 feature 对 | 枚举数据集、固定 seed=20261205 抽 40 个组合；无凭证／容器，未执行真实任务 |
| AgenticFlict 官方仓库 | `experiments/assets/agenticflict/AgenticFlict` | commit `e050289d12c37d90e81f90886a0ecde9a683385a` | 公共记录级 Git replay 与标签核对；不是 Agent 运行 |
| AgenticFlict Zenodo v1 | `experiments/assets/agenticflict/AgenticFlict.tar.gz` | 148,997,478 bytes；SHA-256 `917bd5fcd8daae707c214ac60a11abc68a74d6b19404cd46c470dd61f6583833` | 保存原始数据字节、MD5／SHA-256 和归档预检 |
| AgenticFlict 原始 PR 表 | `experiments/results/agenticflict_replay/archive_preflight/pr_table.csv` | 142,652 行；68,068,020 bytes；SHA-256 `f00568d0ca1447ce64c9eb0cd8293fcfbe42eade447ff15d7c09778fb59e045c` | 固定 seed=20261207，分层抽 20 条并保留 source-row 哈希 |
| Scientific Agent Skills 元数据 | `experiments/sources/scientific-agent-skills-arxiv-2609.00065.json` | arXiv:2609.00065 v2 | 修正书目作者／primaryClass／版本；指导图件审计，不产生实验测量 |
| SAIS／ISSTA 官方网页与 PDF | `paper/submission/venue_watch_20261209/sources/` | 五次 HTML GET 与一份 SAIS CFP PDF，均有响应头、stderr、raw 哈希 | 页限、匿名、投稿入口和动态门槛核查；未投稿或注册 |
| ACM／字体模板 | `paper/issta27/` | acmart、libertine、newtx、inconsolata 等 CTAN ZIP 与安装日志 | 离线构建、冷复现和版面核验；不是研究实证来源 |

### 第三方阅读笔记

- `agents-compat-matrix/notes/seamlock-recon.md`：机制事实、复现命令和对论文定位的修正。
- `agents-compat-matrix/notes/codecrdt-recon.md`：观察配合、CRDT 收敛与 clean-integration 的区别。
- `agents-compat-matrix/notes/cooperbench-recon.md`：任务结构、执行依赖、抽样与阻塞。
- `agents-compat-matrix/PHASE0_REPORT.md`：环境实测、最小原型和“机制证据不是 CIR”的原始边界。

## 3. 20 条公共 PR record-level replay 来源

这些记录用于公共数据与 Git replay 管线验证。`oid_source=raw_simulation_oids` 等字段原样保留；不得写成真实 Agent 会话。

| # | 来源 PR | replay 状态 | 本地记录 |
|---:|---|---|---|
| 1 | https://github.com/13kailouis/hook-gen/pull/41 | clean_merge | `experiments/results/agenticflict_replay/formal/records/13kailouis_hook-gen_41-6b9b527b7e10.json` |
| 2 | https://github.com/B-Adv/pangea-proxy/pull/1 | clean_merge | `experiments/results/agenticflict_replay/formal/records/B-Adv_pangea-proxy_1-3bc402486224.json` |
| 3 | https://github.com/CParaschivDev/Explainable-ML-Bank-Marketing-Campaigns/pull/2 | clean_merge | `experiments/results/agenticflict_replay/formal/records/CParaschivDev_Explainable-ML-Bank-Marketing-Campaigns_2-16a236246e17.json` |
| 4 | https://github.com/Derek-Banker/QuickBooks-GUI-API/pull/4 | clean_merge | `experiments/results/agenticflict_replay/formal/records/Derek-Banker_QuickBooks-GUI-API_4-2bd60f624c56.json` |
| 5 | https://github.com/MengnanTech/visual-flowengine-front/pull/1 | infrastructure_error | `experiments/results/agenticflict_replay/formal/records/MengnanTech_visual-flowengine-front_1-555b22d45ee6.json` |
| 6 | https://github.com/Walter905-creator/fixloapp/pull/11 | textual_conflict | `experiments/results/agenticflict_replay/formal/records/Walter905-creator_fixloapp_11-4c628a0853e3.json` |
| 7 | https://github.com/XamB2836/nummax-app-v2/pull/11 | infrastructure_error | `experiments/results/agenticflict_replay/formal/records/XamB2836_nummax-app-v2_11-6944eaf7d8a7.json` |
| 8 | https://github.com/YuTian-Toby/christmas_tree/pull/1 | clean_merge | `experiments/results/agenticflict_replay/formal/records/YuTian-Toby_christmas_tree_1-c6857e77eea0.json` |
| 9 | https://github.com/coder/coder/pull/18587 | clean_merge | `experiments/results/agenticflict_replay/formal/records/coder_coder_18587-a7d6832bc6db.json` |
| 10 | https://github.com/dvaitam/codeforces/pull/3316 | textual_conflict | `experiments/results/agenticflict_replay/formal/records/dvaitam_codeforces_3316-ea0aebe8dfc6.json` |
| 11 | https://github.com/harritaito/harritaito.github.io/pull/18 | clean_merge | `experiments/results/agenticflict_replay/formal/records/harritaito_harritaito.github.io_18-9b97fab43fea.json` |
| 12 | https://github.com/kazuhideoki/voice_input/pull/37 | textual_conflict | `experiments/results/agenticflict_replay/formal/records/kazuhideoki_voice_input_37-07e163f0ce99.json` |
| 13 | https://github.com/leonardo-matteucci/leonardomatteucci.github.io/pull/157 | textual_conflict | `experiments/results/agenticflict_replay/formal/records/leonardo-matteucci_leonardomatteucci.github.io_157-329c8413f50e.json` |
| 14 | https://github.com/liam-hq/liam/pull/1622 | textual_conflict | `experiments/results/agenticflict_replay/formal/records/liam-hq_liam_1622-e9f319509434.json` |
| 15 | https://github.com/mochilang/mochi/pull/2001 | textual_conflict | `experiments/results/agenticflict_replay/formal/records/mochilang_mochi_2001-fca0fbb79018.json` |
| 16 | https://github.com/satanicway/Test/pull/207 | textual_conflict | `experiments/results/agenticflict_replay/formal/records/satanicway_Test_207-870524ea5f14.json` |
| 17 | https://github.com/sayan919/GIQPy/pull/2 | textual_conflict | `experiments/results/agenticflict_replay/formal/records/sayan919_GIQPy_2-6cbcf7e36f92.json` |
| 18 | https://github.com/thiagoluisbecker/guia_geo/pull/2 | textual_conflict | `experiments/results/agenticflict_replay/formal/records/thiagoluisbecker_guia_geo_2-a755afd04cbc.json` |
| 19 | https://github.com/tvedtorama/CodexTest100/pull/1 | clean_merge | `experiments/results/agenticflict_replay/formal/records/tvedtorama_CodexTest100_1-f5d127ee5c44.json` |
| 20 | https://github.com/zefirior/tastify/pull/38 | clean_merge | `experiments/results/agenticflict_replay/formal/records/zefirior_tastify_38-13e5d81d8435.json` |

完整 base/head OID、simulation OID、source-row SHA-256、record SHA-256 和标签核对见 `experiments/provenance/SOURCE_REGISTRY.json`。

## 4. 官方网页与快照清单

| 来源 | URL | 本地快照 | 传输与核验 |
|---|---|---|---|
| sais_cfp | https://www.usenix.org/conference/sais27/call-for-papers | `paper/submission/venue_watch_20261209/sources/sais_cfp.html` | HTTP 200；SHA-256 `c3336f2518442b9929fa655b9da4ad499246cda4fd235d07d568863cb5430775` |
| sais_home | https://www.usenix.org/conference/sais27 | `paper/submission/venue_watch_20261209/sources/sais_home.html` | HTTP 200；SHA-256 `4933f248b03ef5d7d8a91f36651cc3259be3e467b246ef62cace42a7c77d3ed3` |
| issta_cfp | https://conf.researchr.org/track/issta-2027/issta-2027-research-papers | `paper/submission/venue_watch_20261209/sources/issta_cfp.html` | HTTP 200；SHA-256 `854a68313cd130bfe2fd0347f03c34f4be5b072ee7f25a7d9763d9e0ffbc4354` |
| issta_hotcrp | https://issta2027.hotcrp.com/ | `paper/submission/venue_watch_20261209/sources/issta_hotcrp.html` | HTTP 200；SHA-256 `a5b3bf18672ae1459cc735f9a23269d6631673d04718184c984cafb7ea9aa351` |
| issta_hotcrp_pc | https://issta2027.hotcrp.com/users/pc | `paper/submission/venue_watch_20261209/sources/issta_hotcrp_pc.html` | HTTP 200；SHA-256 `ae239617eaf162af4e16dda6d455c1120e14b46a84bdebb870561c0052a958c0` |
| sais_cfp_linked_pdf | https://www.usenix.org/sites/default/files/sais27_cfp_120826.pdf | `paper/submission/venue_watch_20261209/sources/sais_cfp_linked_pdf.pdf` | HTTP 200；SHA-256 `9396ecc6160bc2b41b2f0413bceb7adfbfe5f420d19dec84f4d014888dfbf853` |

另有 `paper/submission/issta27-cfp.html`、`paper/submission/sais27-cfp.html`、`paper/submission/official_source_receipts.json` 和 `paper/issta27/reference_verification/`，保存早期 CFP 与书目核验链。

## 5. 40 个 CooperBench 候选与公共参考执行

- 原始任务枚举和 40 个抽样：`agents-compat-matrix/results/task_sample_40.json`、`task_sample_40.md`。
- 每个候选的 repo、task、feature、base commit、source URL、fixture 哈希和执行状态：`experiments/provenance/SOURCE_REGISTRY.json` 的 `datasets.t1_cooperbench`。
- 严格本地公共参考准入 3/40；清理恢复派生视图 4/40；正式 confirmatory T1 为 0/40。该口径在 `experiments/provenance/PROVENANCE.md` 明示。
- 这些数字描述任务和参考执行准入，不是 Agent 成功率。

## 6. 读过的内部研究材料与审计轨迹

这里的“内部”指本项目自己产生、并在后续轮次反复读取的材料：

- `experiments/TWO_WEEK_PLAN.md`、`experiments/campaign/PLAN.md`：早期计划。
- `experiments/campaign/AGENT_BASELINE_MATRIX.md`、`AGENT_TASK_ADMISSION.md`：真实 Agent 四臂预注册与准入。
- `experiments/campaign/queue.json`、`heartbeat.json`、`recovery.json`：任务与恢复状态。
- `experiments/campaign/research_log.md`、`campaign/logs/`、`campaign/daily/`：逐轮研究、命令和失败记录。
- `paper/README.md`、`paper/SUBMISSION_CHECKLIST.md`、`paper/submission/AUTHOR_HANDOFF.md`：论文构建和作者门槛。
- 各结果目录中的 `PREREGISTRATION*`、`runs.jsonl`／`DEFAULT_RAW.jsonl`、`SUMMARY*`、`INDEPENDENT_AUDIT*` 和 `development*`／`failed*`。
- `paper/audit_v*.json`、`visual_review_v*.json`、`visual_repeat_v*.json`、build 日志：论文数值与版面复核。
- `RESEARCH_METHODS_AND_DECISIONS_20261211.md`：本次整理的技术路线、方案取舍和失败分析。

## 7. 明确不在档案里伪造的内容

- 不把模型内部逐字推理转储伪装成研究记录；提供的是可核验的方法、理由、决策和失败分析。
- 不补写未保存的外部论文全文，不把 DOI／URL 当作本地附件。
- 不填真实 Agent 的 CIR、Δ、Π、Π_obs、wall/tail、吞吐或 token。
- 不收录项目目录之外的账号环境、浏览器凭证或系统私有文件。项目内若只有示例 token／租约 token，它们属于实验数据，不是 API 凭证。

## 8. 如何继续核对

先查本总账定位路径，再查 `SOURCE_REGISTRY.json` 和全量归档 `manifest/files.jsonl`。后者给出项目内每个文件的 SHA-256；恢复项目后可按原路径重读 raw、源码、网页或回执。若总账概述与原始文件有差异，以原始文件为准。
