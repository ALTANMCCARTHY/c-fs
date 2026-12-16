# Third-party notices

The MIT license in [LICENSE](LICENSE) applies only to original C-fs code
created by the author. The paper, documentation, and generated result data are
licensed under CC BY 4.0 unless stated otherwise (see the README). Third-party
components remain under their own licenses.

> **Status (2026-12-16).** The formal project tree bundles only the ACM template
> files listed below. It does not bundle CooperBench, AgenticFlict, Seamlock, or
> third-party toolchains; those appear only as comparator names and code references.
> The legacy full-research archive (not part of the public formal release) does
> contain external components; the reference-only list below is for that separate
> release.

## Bundled in this repository / formal project tree

| Component | Location | Version | Upstream license | Notes |
|---|---|---|---|---|
| `acmart.cls` | `paper/formal/acmart.cls` | 2.22 (2026/11/24), Copyright 2016–2026 ACM | LaTeX Project Public License 1.3 | The generated class header requires the original source files to accompany the class. The source is included as described below. |
| `acmart.dtx` | `paper/formal/acmart.dtx` | CTAN `acmart` 2.22 source | LaTeX Project Public License 1.3 | Original source file for `acmart.cls`, included for license compliance and transparency. |
| `ACM-Reference-Format.bst` | `paper/formal/ACM-Reference-Format.bst` | 2.2 (Aug 12, 2026) | public domain (declared in its header) | Keep the file header. |
| LPPL 1.3c license text | `paper/formal/LICENSE-LPPL-1.3c.txt` | 1.3c | — | License text for the ACM class/source. |

No other third-party source or dataset was found in the formal project tree.
`Seamlock`, `CooperBench`, and `AgenticFlict` appear only as comparator names and
code references; their repositories and datasets are not bundled.

## Referenced but not bundled (legacy full-research archive)

The following components are mentioned by the broader research record and may appear
in the separate historical full archive. They are not part of this repository or the
formal project-tree release. Every license marked **VERIFY** must be checked at the
pinned commit before any redistribution.

| Component | Use in the research / legacy archive | Pinned version | Upstream license | Redistribution decision |
|---|---|---|---|---|
| Seamlock | protocol-only comparator; source, notes and contract-diff probes | commit `1497bb06d27b5366456e9dd4c65b593740ffe548`; version 0.3.4 | **VERIFY** at upstream repository | reference-only; do not commit without license review |
| CooperBench | task set and sampled task pairs for the planned T1 evaluation | commit `63b9d44d9f39a02fccf5bf0052db48a917a011fd`; 652 feature pairs | **VERIFY** | exclude the dataset and fetch at the pinned version if the license permits |
| AgenticFlict | official repository, Zenodo archive and PR table used for T2 record-level replay | commit `e050289d12c37d90e81f90886a0ecde9a683385a`; Zenodo v1 archive 148,997,478 bytes; PR table 142,652 rows | **VERIFY** | do not publish the dataset until its terms are confirmed |
| Cargo/Rust toolchain | local T1 public-reference execution in the frozen environment | `experiments/assets/toolchains/` | upstream toolchain licenses | never redistribute binaries; install via rustup |
| CTAN packages (`libertine`, `newtx`, `inconsolata`, etc.) | manuscript build and offline cold reproduction | frozen CTAN snapshots in historical directories | each package has its own license | use TeX Live or include only with the required license texts |
| Other external repositories, caches and assets | historical `agents-compat-matrix/external/`, `experiments/assets/`, and submission directories | various, see the full research archive manifest | **VERIFY** | enumerate before release; remove caches and nested `.git` directories |
