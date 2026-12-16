#!/usr/bin/env python3
"""Recover the accidentally removed attempt03 code tree to its recorded hashes."""
import ast_ack5_cold_reproduction as base
import hashlib
import json
from pathlib import Path
import re
import subprocess

BASE = base.ROOT / 'results/ast_ack5_cold_reproduction'
COLD = Path('/tmp/ack5-integrated-source-cold-attempt03')
OUT = BASE / 'attempt05/COLD03_RECOVERY.json'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    if OUT.exists():
        raise SystemExit('recovery report already exists')
    prior = json.loads((BASE / 'attempt03/COLD_REPRODUCTION_REPORT.json').read_text())
    cleanup = json.loads((BASE / 'attempt05/STAGING_CLEANUP.json').read_text())
    report = {'schema': 'ack5-cold03-code-recovery-v1', 'started_at': base.now(),
              'reason': 'temporary cleanup removed the experiments parent before child-level keep rules could apply',
              'cleanup_erratum': 'STAGING_CLEANUP.json incorrectly listed attempt03 code as retained; this recovery restores and verifies it',
              'cleanup_record_sha256': hashlib.sha256((BASE / 'attempt05/STAGING_CLEANUP.json').read_bytes()).hexdigest(),
              'suite_or_probes_rerun': False, 'real_agent_results': None}
    import zipfile
    with zipfile.ZipFile(base.ZIP) as zf:
        for info in zf.infolist():
            if info.filename.startswith(('experiments/cfs/', 'experiments/pipeline/', 'experiments/tests/')):
                zf.extract(info, COLD)
    builds = []
    replacements = {}
    for row in prior['c_rebuilds']:
        source = COLD / row['source']; binary = source.with_suffix('.so')
        before_source = sha(source); before_binary = sha(binary)
        if before_source != row['original_source_sha256'] or before_binary != row['original_binary_sha256']:
            raise RuntimeError('original ZIP hash mismatch at ' + row['source'])
        text = source.read_text()
        for old in row['old_embedded_defaults']:
            text = text.replace('"' + old + '"', '"' + row['new_default'] + '"')
        source.write_text(text)
        proc = subprocess.run(['gcc', '-shared', '-fPIC', '-O2', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                               '-o', str(binary), str(source), '-ldl'], capture_output=True, text=True)
        restored = {'source': row['source'], 'returncode': proc.returncode,
                    'expected_source_sha256': row['cold_source_sha256'], 'actual_source_sha256': sha(source),
                    'expected_binary_sha256': row['cold_binary_sha256'], 'actual_binary_sha256': sha(binary),
                    'stderr': proc.stderr}
        restored['exact_match'] = (proc.returncode == 0 and restored['expected_source_sha256'] == restored['actual_source_sha256']
                                   and restored['expected_binary_sha256'] == restored['actual_binary_sha256'])
        builds.append(restored)
        replacements[row['original_source_sha256']] = row['cold_source_sha256']
        replacements[row['original_binary_sha256']] = row['cold_binary_sha256']
    changed = []
    replacement_count = 0
    for base_name in ('pipeline', 'tests'):
        for path in sorted((COLD / 'experiments' / base_name).rglob('*.py')):
            rel = path.relative_to(COLD).as_posix()
            if rel.startswith(base.EXCLUDED_PREFIXES):
                continue
            before = path.read_text(); after = before
            for old, new in sorted(replacements.items()):
                count = after.count(old)
                if count:
                    after = after.replace(old, new); replacement_count += count
            if after != before:
                path.write_text(after); changed.append(rel)
    report.update(builds=builds, exact_rebuilds=sum(x['exact_match'] for x in builds),
                  hash_anchor_replacement_count=replacement_count,
                  expected_replacement_count=prior['hash_anchor_relocation']['replacement_count'],
                  changed_files=changed, expected_changed_files=prior['hash_anchor_relocation']['changed_files'],
                  default_sha256=sha(COLD / 'experiments/cfs/symbol/symbol_diff.py'))
    report['status'] = 'passed' if (report['exact_rebuilds'] == 8
        and replacement_count == prior['hash_anchor_relocation']['replacement_count']
        and changed == prior['hash_anchor_relocation']['changed_files']
        and report['default_sha256'] == base.EXPECTED_ACK5) else 'failed'
    report['completed_at'] = base.now()
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'exact_rebuilds': report['exact_rebuilds'],
                      'replacement_count': replacement_count, 'changed_files': len(changed),
                      'report_sha256': sha(OUT)}, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
