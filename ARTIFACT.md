# Artifact and reproducibility

Public artifact for **C-fs: Zero-Cooperation Write-Time Enforcement for Multi-Agent
Software Engineering** (18-page formal paper, 2026-12-13).

## Two distributions

| Distribution | Contents | Where |
|---|---|---|
| GitHub repository (this repository) | Code, tests, scripts, manuscript sources/PDF, figure sources/data, documentation, `PATH_MAP.json`, `PACKAGE_CONTENTS.json` | this repository |
| Frozen formal project tree | All formal-tree code, tests, scripts, manuscript, figure sources/data and configuration, plus `experiments/results/` (511,489 files) and `MANIFEST.jsonl` | `C-fs_Formal_Project_Tree.zip`, [https://github.com/Ohalajonse/c-fs/releases](https://github.com/Ohalajonse/c-fs/releases) |

The frozen zip is 512,248,888 bytes with SHA-256
`d36071e4d87fb1dcfa633ddcf450dd86fa8485f0825d1acbae449875c90a4b2b`. It contains
511,902 files and extracts to a top-level `C-fs_Formal_Project/` directory. Its
`MANIFEST.jsonl` lists 511,901 files with size and SHA-256; every entry was verified
on 2026-12-16. The companion record is
[`C-fs_Formal_Project_Tree_Validation.json`](C-fs_Formal_Project_Tree_Validation.json).

Use the extracted `C-fs_Formal_Project/` directory as the project root for the result
paths in the paper's Appendix A. The 1.2 GB result tree is not stored in Git.

## Scope

- This artifact corresponds to the **18-page formal paper**.
- The earlier 97-page working paper and the historical `FULL_RESEARCH_ARCHIVE_20261211.zip`
  (8.6 GB, nine parts) are not part of this repository or the formal project tree release.
  Appendix A of the manuscript still names that historical archive; it should be read as
  a reference to the broader project record, not as a file required by the formal-paper
  experiments. The complete current result tree is the formal project tree release above.
- The pre-registered four-arm LLM-agent study has not been executed. No agent-level CIR,
  Δ, Π, Π_obs, wall/tail latency, throughput, or token outcomes are reported.

## Requirements

- Linux with glibc and dynamically linked processes.
- GCC supporting GNU11 and Python 3 for the mechanism experiments.
- Python 3 with Matplotlib and PyMuPDF for the figure and manuscript-validation scripts,
  and a TeX installation with `pdflatex` and `bibtex` to rebuild the PDF.
- No root, Docker, model credentials, or browser state is required for the mechanism
  experiments. Measurements are tied to the recorded local filesystem, runtime, toolchain,
  and Unix-socket service.

## Reproduction entry points

The complete frozen result tree is needed for the experimental matrices. After
downloading and extracting it, the worked example in the project READMEs is:

```bash
# mechanism and pipeline checks (from the project root)
cd experiments
bash scripts/run_local_validation.sh
python3 -m unittest discover -s tests

# rebuild the figures and manuscript
cd ../paper/formal
./build.sh
```

The paper's Appendix A reproduction sequence is:

1. rebuild the C variants with the recorded GNU11 flags;
2. run the focused unit and integration suite;
3. verify raw-output guards;
4. execute only a selected frozen matrix into a new result directory;
5. run the independent disk auditor;
6. rebuild figures from retained summaries and plotted data;
7. compile the manuscript with pdflatex and bibtex.

The full project tree release includes an `experiments/README.md` with the detailed
command list and study-by-study descriptions. Do not overwrite non-empty formal result
directories; a missing raw record or an unexpected final hash should stop admission to a
summary table.

## Paths

`PATH_MAP.json` maps the compact path names used in the paper's Appendix A to their
versioned directories in the project tree. The project-tree release also contains
`PACKAGE_CONTENTS.json`, `MANIFEST.jsonl`, and the original artifact README.

## Integrity and result admission

- The complete tree's `MANIFEST.jsonl` gives the byte count and SHA-256 of every archived
  source/result file.
- Non-empty formal result directories are never overwritten.
- Failed attempts and development probes are retained; they are not silently deleted.
- Unknown semantic observations and syntactic parse failures are handled as specified in
  the paper and are never relabelled as correct or incorrect scored decisions.
- Hashes establish consistency between retained files; they are not evidence of semantic
  correctness.

## Evidence levels

| Level | What it is | What it is not |
|---|---|---|
| Mechanism | Real local `LD_PRELOAD`-gate writes, real processes, errno, final bytes, leases | an LLM task trajectory |
| Algorithm | differ/statistics runs and controlled fixtures without an Agent | an Agent outcome |
| Adapter | deterministic local-process pipeline checks | model-driven behavior |
| Record replay | public pull-request record-level Git replay | LLM execution |
| Four-arm LLM study | pre-registered design and local runner validation only | not executed; no CIR, Δ, Π or Π_obs |

## Licenses and third-party material

- Code: MIT ([LICENSE](LICENSE)).
- Paper, documentation, and generated result data: CC BY 4.0
  ([LICENSE-CC-BY-4.0.txt](LICENSE-CC-BY-4.0.txt)).
- The ACM `acmart.cls` template is distributed under LPPL 1.3 with its source
  `acmart.dtx` and license text included; `ACM-Reference-Format.bst` is public domain.
  See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- The formal project tree does not bundle CooperBench, AgenticFlict, Seamlock, or
  third-party toolchains; those names appear only as comparators/references.

## Contact

Open an issue for reproducibility questions, or contact Jiawei Zhao at 15001328501@163.com.
