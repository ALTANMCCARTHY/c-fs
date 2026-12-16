# Contributing

This repository is a research artifact tied to a frozen paper version. Issues and pull
requests about reproducibility, build problems, and documentation are welcome.

## Please keep in mind

- **Do not edit frozen results to make a check pass.** If an audit fails, open an
  issue with the failing command and the saved output. Raw records and failed
  attempts are evidence and are intentionally preserved.
- Changes to the mechanism or the experimental protocol belong in a separate
  branch or a new experimental round; they are not part of the frozen artifact.
- If you add a third-party file, dataset, or toolchain, add its component, pinned
  version, license, and redistribution status to `THIRD_PARTY_NOTICES.md` first.
- Do not add model credentials, personal paths, private data, or tokens to the
  repository.

## Scope

This is not a production or security-boundary project. See the evidence boundary
section of the README before interpreting or extending results.
