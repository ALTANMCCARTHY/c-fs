# ACK5 self-contained source + declared-fixture cold reproduction

This archive carries the ACK5 integrated-source ZIP, the complete declared frozen-fixture tree, its 132,262-file hash ledger, and a standalone Python runner. It does **not** import code or read fixture payloads from the original project.

## What a successful run proves

A successful run proves only that the declared source+fixture data closure can be extracted from this archive and reproduce the current 299-test mechanism/fixture suite, eight C rebuilds, and three default-path real-write probes under the recorded Linux/Python/GCC toolchain. The original absolute project path is used only as a mountpoint: inside a user/mount namespace it is covered by this archive's read-only `fixtures/` tree.

This is **not** a source-only claim, a new formal gate matrix, an ACK5 promotion, a cross-platform portability claim, a fix proof for the earlier live-adapter timing failure, or real LLM Agent evidence. CIR, Delta, Pi, Pi_obs, latency, throughput, token, and uptake metrics remain null.

## Requirements

- Linux with unprivileged user and mount namespaces (`unshare --user --map-root-user --mount`)
- Python 3.12 or a compatible Python 3
- GCC supporting `-shared -fPIC -O2 -std=gnu11 -Wall -Wextra -Werror`
- Enough storage for archive extraction and test outputs
- The recorded original absolute project path must exist as a mountpoint. It is hidden during tests and is not an input data dependency.

## Run

Extract the archive into a new directory outside the original project, then choose a new output directory outside both that extraction and the original project:

    python3 run_cold.py --output /absolute/path/to/new-cold-output

The runner refuses to overwrite an existing output. It verifies every archive payload before execution, independently materializes the complete frozen runtime (including empty directories, results, configs, assets, provenance and repository metadata) with per-file length/SHA-256 checks, and only then overlays the nested 233-member ACK5 source ZIP. This full materialization is required: the first archive attempt, which overlaid source onto an otherwise empty runtime, preserved a 233-test run with 48 errors and one failure. The runner then rebuilds the C gates with the relocated ACK5 default, removes `WG_SYMBOL_DIFF`, `LD_PRELOAD`, and `PYTHONPATH`, runs the suite and probes, and rechecks every packaged fixture hash afterward.

The terminal report is `COLD_RUN_REPORT.json`; raw build, suite, and probe logs are under `logs/`. A failed run is preserved rather than silently rerun or replaced.

## Integrity

`ACK5_SELF_CONTAINED_MANIFEST.json` binds every other archive member by path, byte length, and SHA-256. `FIXTURE_ALIAS_MANIFEST.jsonl` separately binds every fixture. The source ZIP retains SHA-256 `eae7497076413ad96ba39c613badba2ff719de335a160bea87370b921e979ccb`; the ACK5 default remains `a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1`, while the stable default in the fixture view remains `02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4`.
