#!/usr/bin/env python3
"""Package the formal C-fs paper and its corresponding source/evidence tree."""
from pathlib import Path
import hashlib
import json
import os
import time
import zipfile

ROOT = Path('/home/user/Doubao/chats/38458499645828354')
PREFIX = 'C-fs_Formal_Project'
OUT = ROOT / 'C-fs_Formal_Project_Tree.zip'
MANIFEST = ROOT / 'C-fs_Formal_Project_Tree_Manifest.jsonl'
VALIDATION = ROOT / 'C-fs_Formal_Project_Tree_Validation.json'
README = ROOT / 'C-fs_Formal_Project_README.md'
SCRIPT = ROOT / 'package_formal_project.py'

ROOTS = [
    'paper/formal',
    'experiments/cfs', 'experiments/pipeline', 'experiments/tests',
    'experiments/scripts', 'experiments/configs', 'experiments/README.md',
    'experiments/results/write_paths_symbol_api',
    'experiments/results/lease_nonopen_overlap_ttl_alias',
    'experiments/results/adversarial/stress',
    'experiments/results/retry_matrix',
    'experiments/results/indexed_leases',
    'experiments/results/ast_cost',
    'experiments/results/persistent_symbol',
    'experiments/results/refmap_registration/formal',
    'experiments/results/verdict_audit_append/benchmark',
    'experiments/results/verdict_server_trace',
    'experiments/results/connection_reuse',
    'experiments/results/confirmatory_runner',
    'experiments/results/agent_channel_live',
    'experiments/results/agent_channel_cd_adversarial',
    'experiments/results/protocol_baseline_study',
    'experiments/results/robustness',
    'experiments/results/cow_residual',
    'experiments/results/lease_crossowner_nonopen_concurrency_ttl',
    'experiments/results/lease_crossowner_propagation',
    'experiments/results/lease_crossowner_rowcount',
    'experiments/results/lease_crossowner_rowcount_nonopen',
    'experiments/results/lease_crossowner_overflow',
    'experiments/results/lease_nonopen_occ_ttl_ablation',
    'experiments/results/lease_nonopen_multiwriter_ablation',
    'experiments/results/lease_nonopen_overlapping_interleavings',
    'experiments/results/ast_contract_semantics_ack1',
    'experiments/results/ast_decorator_semantics_ack2',
    'experiments/results/ast_nested_factory_ack3',
    'experiments/results/ast_indirect_return_ack4',
    'experiments/results/ast_indirect_return_ack4_statistics',
    'experiments/results/ast_ack5_formal',
    'experiments/results/ast_ack5_formal_statistics',
    'experiments/results/ast_ack5_unknown_policy_v63',
    'experiments/results/ast_ack5_bounded_residual_v64',
    'experiments/results/ast_ack5br_compat_integration_v65',
    'experiments/results/ast_ack5br_default_propagation_v66',
    'experiments/results/ast_ack5_nonopen_robustness',
    'experiments/results/ast_ack5_adversarial_scale',
    'experiments/results/ast_ack5_barrier_overlap',
    'experiments/results/ast_ack5_barrier_paired',
    'experiments/results/ast_ack5_interleaved_ablation',
    'experiments/results/ast_ack5_residual_unknown',
    'experiments/results/ast_ack5_boundary_probe',
    'experiments/results/ast_source_propagation_ack5',
]

PATH_MAP = {
    'path_semantics': 'Paths are relative to the project root in this archive.',
    'experiments/cow_symbol/': ['experiments/cfs/', 'experiments/pipeline/cow_residual.py'],
    'experiments/persistent_symbol/': ['experiments/pipeline/persistent_symbol.py', 'experiments/results/persistent_symbol/'],
    'experiments/confirmatory_runner.py': ['experiments/pipeline/confirmatory_runner.py'],
    'experiments/agent_study_statistics.py': ['experiments/pipeline/agent_study_statistics.py'],
    'results/nonopen_alias/formal/': ['experiments/results/lease_nonopen_overlap_ttl_alias/'],
    'results/live_agent_integration/': ['experiments/results/agent_channel_live/', 'experiments/results/agent_channel_cd_adversarial/'],
    'results/lease_concurrency/': ['experiments/results/lease_crossowner_nonopen_concurrency_ttl/'],
    'results/crossowner/': ['experiments/results/lease_crossowner_propagation/'],
    'results/rowcount_overflow/': ['experiments/results/lease_crossowner_rowcount/', 'experiments/results/lease_crossowner_overflow/'],
    'results/ack1_callable_kind/': ['experiments/results/ast_contract_semantics_ack1/'],
    'results/ack2_decorator/': ['experiments/results/ast_decorator_semantics_ack2/'],
    'results/ack3_returned_nested/': ['experiments/results/ast_nested_factory_ack3/'],
    'results/ack4_indirect_return/': ['experiments/results/ast_indirect_return_ack4/', 'experiments/results/ast_indirect_return_ack4_statistics/'],
    'results/ack5_formal/': ['experiments/results/ast_ack5_formal/', 'experiments/results/ast_ack5_formal_statistics/'],
    'results/ack5fc_policy/': ['experiments/results/ast_ack5_unknown_policy_v63/'],
    'results/ack5br_policy/': ['experiments/results/ast_ack5_bounded_residual_v64/'],
    'results/ack5br_gate/': ['experiments/results/ast_ack5br_compat_integration_v65/'],
    'results/ack5br_default_v66/': ['experiments/results/ast_ack5br_default_propagation_v66/'],
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    missing = [rel for rel in ROOTS if not (ROOT / rel).exists()]
    if missing:
        raise FileNotFoundError(f'Missing required roots: {missing}')
    file_count = 0
    total_bytes = 0
    started = time.time()
    with open(MANIFEST, 'w', encoding='utf-8') as manifest, zipfile.ZipFile(
        OUT, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True
    ) as zf:
        def add_bytes(rel, data):
            nonlocal file_count, total_bytes
            zf.writestr(f'{PREFIX}/{rel}', data)
            manifest.write(json.dumps({'path': rel, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}, sort_keys=True) + '\n')
            file_count += 1
            total_bytes += len(data)

        def add_file(path, rel):
            nonlocal file_count, total_bytes
            st = path.stat()
            info = zipfile.ZipInfo(f'{PREFIX}/{rel}', time.localtime(st.st_mtime)[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (st.st_mode & 0xFFFF) << 16
            h = hashlib.sha256()
            with open(path, 'rb') as src, zf.open(info, 'w', force_zip64=True) as dst:
                for chunk in iter(lambda: src.read(1024 * 1024), b''):
                    h.update(chunk)
                    dst.write(chunk)
            manifest.write(json.dumps({'path': rel, 'bytes': st.st_size, 'sha256': h.hexdigest()}, sort_keys=True) + '\n')
            file_count += 1
            total_bytes += st.st_size
            if file_count % 10000 == 0:
                print(f'progress files={file_count} MiB={total_bytes/1048576:.1f} elapsed={time.time()-started:.1f}s', flush=True)

        add_bytes('README.md', README.read_bytes())
        add_bytes('PATH_MAP.json', (json.dumps(PATH_MAP, indent=2, sort_keys=True) + '\n').encode())
        add_bytes('tools/package_formal_project.py', SCRIPT.read_bytes())

        for rel_root in ROOTS:
            print(f'adding {rel_root}', flush=True)
            path = ROOT / rel_root
            if path.is_file():
                add_file(path, rel_root)
                continue
            for base, dirs, files in os.walk(path):
                dirs[:] = sorted(d for d in dirs if d not in {'__pycache__', '.git'})
                for name in sorted(files):
                    if name.endswith(('.pyc', '.pyo')):
                        continue
                    p = Path(base) / name
                    add_file(p, p.relative_to(ROOT).as_posix())

        contents = {
            'status': 'COMPLETE',
            'project_root': PREFIX,
            'source_and_result_files': file_count,
            'source_and_result_bytes': total_bytes,
            'included_roots': ROOTS,
            'manifest': 'MANIFEST.jsonl',
            'elapsed_seconds_before_manifest_and_integrity_check': round(time.time() - started, 3),
        }
        add_bytes('PACKAGE_CONTENTS.json', (json.dumps(contents, indent=2, sort_keys=True) + '\n').encode())
    manifest_sha = sha256_file(MANIFEST)
    with zipfile.ZipFile(OUT, 'a', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(MANIFEST, f'{PREFIX}/MANIFEST.jsonl')
        archive_entries = len(zf.infolist())
    print('testing ZIP CRC integrity', flush=True)
    with zipfile.ZipFile(OUT) as zf:
        bad = zf.testzip()
    if bad is not None:
        raise RuntimeError(f'ZIP CRC failure: {bad}')
    validation = {
        'status': 'PASS',
        'zip_crc_test': 'PASS',
        'archive_entries': archive_entries,
        'manifest_entries': file_count,
        'uncompressed_source_and_result_bytes': total_bytes,
        'zip_bytes': OUT.stat().st_size,
        'zip_sha256': sha256_file(OUT),
        'manifest_bytes': MANIFEST.stat().st_size,
        'manifest_sha256': manifest_sha,
        'elapsed_seconds': round(time.time() - started, 3),
        'scope': 'Formal paper project plus corresponding source, tests, figure scripts, and final result roots; historical development-only duplicates are not repeated.',
    }
    VALIDATION.write_text(json.dumps(validation, indent=2, sort_keys=True) + '\n')
    print(json.dumps(validation, indent=2, sort_keys=True), flush=True)


if __name__ == '__main__':
    main()
