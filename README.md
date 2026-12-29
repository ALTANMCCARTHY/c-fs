# C-fs
#[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25745357.svg)](https://doi.org/10.5281/zenodo.25745357)
**Zero-Cooperation Write-Time Enforcement for Multi-Agent Software Engineering**

[Paper (PDF)](paper/formal/main.pdf) · [Complete project tree](https://github.com/Ohalajonse/c-fs/releases/tag/v0.66) · [Reproducibility](ARTIFACT.md) · [Citation](#citation)

> **Release status.** This repository is the code-first GitHub release for the 18-page formal
> manuscript. The complete frozen project tree — including all 511,489 result files and
> `MANIFEST.jsonl` — is distributed separately as `C-fs_Formal_Project_Tree.zip`
> (see [ARTIFACT.md](ARTIFACT.md)). The pre-registered four-arm LLM-agent study has not
> been executed; no agent-level CIR, Δ, Π, Π_obs, latency, throughput, or token outcomes
> are reported.

## What C-fs is

C-fs is an unprivileged Linux write-time enforcement layer for parallel coding agents that
share a repository. It intercepts libc-mediated file writes with `LD_PRELOAD`, stages
candidate bytes in a copy-on-write shadow, computes an incremental symbol-level contract
diff, and refuses a covered contract conflict with another agent's live lease with `EACCES`
before the candidate bytes replace the target. A stale candidate returns `EAGAIN` instead of
overwriting a newer commit. Structured refusal records are optional and are not part of the
safety decision.

The paper separates three levels of cooperation:

| Level | What it requires | Paper arm |
|---|---|---|
| **L0** | environment enforcement; no coordination protocol is required | C |
| **L1** | L0 plus optional structured observation | D |
| **L2** | voluntary protocol adoption (leases, messages, finish gates) | B |

Arm A is no mediation. The main outcome is the **clean-integration rate (CIR)**: the
fraction of task runs whose final workspace passes compilation, task tests, and contract
acceptance. The paper decomposes four-arm differences into the protocol premium
Π = CIR_B − CIR_A, the residual enforcement advantage Δ = CIR_C − CIR_B, and the
observation premium Π_obs = CIR_D − CIR_C.

## Evidence boundary (read first)

- This repository accompanies a write-time **mechanism** paper. Reported measurements are
  real local `LD_PRELOAD`-gated writes, deterministic local-process adapters, and
  record-level replays. They are not LLM task outcomes.
- **The pre-registered four-arm LLM-agent study has not been executed.** CIR, Δ, Π,
  Π_obs, task-level wall/tail latency, throughput, and token outcomes are deliberately
  absent. A null measurement is not zero.
- **Not a sandbox.** Coverage is limited to dynamically linked, libc-mediated file
  operations. Raw syscalls, static binaries, hard-link aliases, and direct `SYS_clone`
  bypass the prototype. Do not use C-fs as a security boundary.
- OCC protects a newer commit from an older shadow; it does not merge or repair code.
  `EACCES` (contract conflict) and `EAGAIN` (stale base) are distinct outcomes.
- Measurements are environment-specific: the recorded local filesystem, runtime, toolchain,
  and Unix-socket service matter.

## Selected mechanism results

- 20/22 adversarial contract-conflict write idioms are contained or recorded; raw syscalls
  and hard-link aliases remain bypasses.
- In a bounded retry matrix with up to eight writers, 1,330/1,330 compatible writer
  instances commit. Indexed lease lookup scales to 20,000 entries.
- ACK1–ACK5BR expose and repair callable-kind, decorator, nested-return, alias, and
  bounded-exposure contract errors while reporting missed and false refusals separately.
  The formal ACK5 denominator is 528 non-parse denials / 348 compatible admissions. The
  v0.66 default-path matrix adds 492 writes: 192 scored non-parse denials and 228 compatible
  admissions, with 60 unknown observations excluded and 12 parse failures closed (observed
  totals: 204 denies / 288 admits).
- Component optimizations, each measured in its own round: a persistent verdict service
  saves 130.44–134.16 ms; memfd shared references save another 10.93–11.46 ms; pre-opened
  append-descriptor auditing saves 7.856–9.815 ms end to end. These are distinct components,
  not one additive speedup.
- Exact definitions, denominators, independent audits, and limitations are in the paper.

## Repository layout

```text
paper/formal/     18-page manuscript (LaTeX, PDF, figures, plotted data, provenance, build scripts)
experiments/      C interposition library, pipeline, tests, scripts, configs; no raw results
experiments/results/  placeholder README; the full result tree lives in the project-tree release
tools/            packaging/validation helper
PATH_MAP.json     mapping for compact result path names used in the paper's Appendix A
READING_LEDGER_20261211.md / RESEARCH_METHODS_AND_DECISIONS_20261211.md
                   reading and decision records referenced by the artifact appendix
```

The large `experiments/results/` tree is intentionally not stored in Git. The archival
`C-fs_Formal_Project_Tree.zip` contains it together with `MANIFEST.jsonl` and the original
artifact README; see [ARTIFACT.md](ARTIFACT.md). This repository corresponds to the
18-page formal paper, not to the earlier 97-page working-paper project.

## Getting started (Linux)

Requirements for the mechanism experiments: Linux, a C toolchain with GNU11, and Python 3.
The prototype needs no root, Docker, model credentials, or browser state. The four-arm LLM
study is not executable from this artifact and is not included as completed evidence.

The project's own entry points (see [experiments/README.md](experiments/README.md)) are:

```bash
cd experiments
bash scripts/run_local_validation.sh       # local mechanism and pipeline validation
python3 -m unittest discover -s tests     # unit/integration suite
```

The manuscript is rebuilt with:

```bash
cd paper/formal
./build.sh
```

The paper's full reproduction sequence (Appendix A) is: rebuild the C variants with the
recorded GNU11 flags; run the focused unit and integration suite; verify raw-output guards;
execute a selected frozen matrix into a new result directory; run the independent disk
auditor; rebuild figures from retained summaries; and compile the manuscript with
`pdflatex` and `bibtex`. The complete frozen result tree is required for the matrix steps.
Non-empty formal result directories are never overwritten; a missing raw record or an
unexpected final hash stops admission to a summary table.

## Citation

```bibtex
@misc{zhao2026cfs,
  author       = {Zhao, Jiawei},
  title        = {{C-fs}: Zero-Cooperation Write-Time Enforcement for Multi-Agent Software Engineering},
  year         = {2026},
  howpublished = {Preprint},
  note         = {Independent Researcher. Code and artifact: Ohalajonse/c-fs and https://github.com/Ohalajonse/c-fs/releases/tag/v0.66}
}
```

[CITATION.cff](CITATION.cff) is provided for GitHub's citation support.

## License

- Code: MIT — see [LICENSE](LICENSE).
- Paper, documentation, and generated result data: CC BY 4.0 — see
  [LICENSE-CC-BY-4.0.txt](LICENSE-CC-BY-4.0.txt).
- Third-party components keep their own licenses. The ACM template files are covered by
  LPPL 1.3 (source included) and public domain, respectively; see
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Contact

Jiawei Zhao, Independent Researcher — 15001328501@163.com.
For reproducibility questions, please open an issue in this repository.
