#!/usr/bin/env python3
"""Attempt 02: cold ACK5 source with an explicit frozen dependency closure.

The original project is bind-hidden by the cold root. Absolute paths embedded in
frozen historical records therefore resolve to the cold copies, never the
original project. Dependencies are evidence inputs, not newly generated results.
"""
from __future__ import annotations

import ast_ack5_cold_reproduction as base
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import time
import zipfile

ROOT = base.ROOT
PROJECT = base.PROJECT
OUT = ROOT / 'results/ast_ack5_cold_reproduction/attempt02'
ZIP = base.ZIP
COLD = Path('/tmp/ack5-integrated-source-cold-attempt02')
EXPECTED_ZIP = base.EXPECTED_ZIP
EXPECTED_ACK5 = base.EXPECTED_ACK5
EXCLUDED_PREFIXES = base.EXCLUDED_PREFIXES
FIXTURE_ROOTS = [
    'experiments/configs',
    'experiments/assets/agenticflict/AgenticFlict',
    'experiments/provenance',
    'experiments/results/verdict_audit_append',
    'experiments/results/lease_acquire_race',
    'experiments/results/lease_acquire_race_baseline',
    'experiments/results/lease_cross_owner_scale',
    'experiments/results/lease_cross_owner_scale_failed_01',
    'experiments/results/lease_crossowner_nonopen_concurrency_ttl',
    'experiments/results/lease_crossowner_nonopen_concurrency_ttl_dev_01',
    'experiments/results/lease_crossowner_nonopen_concurrency_ttl_dev_02',
    'experiments/results/lease_crossowner_nonopen_concurrency_ttl_dev_03',
    'experiments/results/lease_crossowner_overflow',
    'experiments/results/lease_crossowner_overflow_dev_01',
    'experiments/results/lease_crossowner_overflow_dev_02',
    'experiments/results/lease_crossowner_propagation',
    'experiments/results/lease_crossowner_propagation_dev_01',
    'experiments/results/lease_crossowner_propagation_dev_02',
    'experiments/results/lease_crossowner_rowcount',
    'experiments/results/lease_crossowner_rowcount_dev_01',
    'experiments/results/lease_crossowner_rowcount_nonopen',
    'experiments/results/lease_crossowner_rowcount_nonopen_dev_01',
    'experiments/results/lease_crossowner_rowcount_nonopen_probe_01',
    'experiments/results/lease_nonopen_multiwriter_ablation',
    'experiments/results/lease_nonopen_multiwriter_ablation_dev_01',
    'experiments/results/lease_nonopen_multiwriter_ablation_dev_02',
    'experiments/results/lease_nonopen_occ_ttl_ablation',
    'experiments/results/lease_nonopen_occ_ttl_ablation_dev_01',
    'experiments/results/lease_nonopen_occ_ttl_ablation_dev_02',
    'experiments/results/lease_nonopen_occ_ttl_ablation_dev_03',
    'experiments/results/lease_nonopen_occ_ttl_ablation_dev_04',
    'experiments/results/lease_nonopen_overlap_ttl_alias',
    'experiments/results/lease_nonopen_overlap_ttl_alias_dev_01',
    'experiments/results/lease_nonopen_overlapping_interleavings',
    'experiments/results/lease_nonopen_overlapping_interleavings_dev_01',
    'experiments/results/lease_nonopen_overlapping_interleavings_dev_02',
    'experiments/results/lease_nonopen_overlapping_interleavings_dev_03',
    'experiments/results/lease_nonopen_overlapping_interleavings_dev_04',
    'experiments/results/protocol_baseline_study',
]
FIXTURE_FILES = [
    'paper/main.tex',
    'CMU工作论文_v0.28_源码图件.zip',
    '零配合写时协调_v0.28_实验包.zip',
    'experiments/campaign/logs/overflow-dev-01.log',
    'experiments/campaign/logs/overflow-dev-02.log',
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def isolated(cold_experiments: Path, args: list[str]) -> list[str]:
    shell = '''set -euo pipefail
mount --bind "$1" "$2"
mount -o remount,bind,ro "$2"
test -f "$2/COLD_ORIGIN_MARKER.json"
cd "$3"
exec "$4" "${@:5}"
'''
    return ['unshare', '--user', '--map-root-user', '--mount', 'bash', '-c', shell,
            'ack5-cold-closure', str(COLD), str(PROJECT), str(cold_experiments), sys.executable] + args


def main() -> int:
    if OUT.exists() or COLD.exists():
        raise SystemExit('attempt02 output or cold root already exists')
    OUT.mkdir(parents=True)
    COLD.mkdir()
    logs = OUT / 'logs'
    logs.mkdir()
    shutil.copyfile(__file__, OUT / 'runner_snapshot.py')
    frozen_before = {rel: sha(PROJECT / rel) for rel in base.FROZEN}
    if frozen_before != base.FROZEN:
        raise SystemExit('frozen anchor mismatch')
    report = {
        'schema': 'ack5-integrated-source-cold-reproduction-closure-v1',
        'started_at': base.now(), 'status': 'in_progress', 'seed': None,
        'randomization': 'no new stochastic experiment; PYTHONHASHSEED=0; test designs unchanged',
        'source_zip': str(ZIP), 'source_zip_sha256': sha(ZIP), 'cold_root': str(COLD),
        'original_project_access': 'original project bind-hidden by COLD; historical absolute paths resolve only to cold copies',
        'dependency_policy': 'explicit copied frozen fixtures plus recursive exact-file closure from JSON/JSONL path values and keys',
        'dependencies_are_new_results': False, 'new_formal_matrix_writes': 0,
        'ack5_promoted': False, 'real_agent_results': None,
        'versions': {'python': sys.version, 'platform': __import__('platform').platform(),
                     'gcc': subprocess.run(['gcc', '-dumpfullversion'], capture_output=True, text=True).stdout.strip()},
        'frozen_anchors_before': frozen_before,
    }

    def save():
        (OUT / 'COLD_REPRODUCTION_REPORT.json').write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    save()
    manifest_rows = []
    manifest_seen = set()

    def record_file(rel: str, origin: str) -> None:
        if rel in manifest_seen:
            return
        src = PROJECT / rel
        dst = COLD / rel
        if not src.is_file():
            raise FileNotFoundError(src)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copy2(src, dst)
        row = {'path': rel, 'bytes': src.stat().st_size, 'sha256': sha(src),
               'cold_sha256': sha(dst), 'origin': origin,
               'evidence_class': 'frozen_external_fixture_not_new_result'}
        if row['sha256'] != row['cold_sha256']:
            raise RuntimeError('copy hash mismatch ' + rel)
        manifest_seen.add(rel)
        manifest_rows.append(row)

    def copy_root(rel: str) -> None:
        src = PROJECT / rel
        if not src.exists():
            raise FileNotFoundError(src)
        if src.is_file():
            record_file(rel, 'initial_root')
            return
        for path in sorted(src.rglob('*')):
            if path.is_file():
                record_file(path.relative_to(PROJECT).as_posix(), 'initial_root')

    try:
        with zipfile.ZipFile(ZIP) as zf:
            assert zf.testzip() is None
            manifest = json.loads(zf.read('ACK5_INTEGRATED_SOURCE_MANIFEST.json'))
            for row in manifest['files']:
                assert hashlib.sha256(zf.read(row['path'])).hexdigest() == row['sha256']
            zf.extractall(COLD)
        cold_experiments = COLD / 'experiments'
        (cold_experiments / 'results').mkdir()
        (cold_experiments / 'campaign/logs').mkdir(parents=True)
        (COLD / 'COLD_ORIGIN_MARKER.json').write_text(json.dumps({
            'cold_root': str(COLD), 'source_zip_sha256': EXPECTED_ZIP,
            'original_project_hidden': True}) + '\n')
        report['source_members'] = len(manifest['files']) + 1
        report['source_crc_and_member_hashes_passed'] = True
        save()

        for rel in FIXTURE_ROOTS + FIXTURE_FILES:
            copy_root(rel)
        registry = json.loads((PROJECT / 'experiments/provenance/SOURCE_REGISTRY.json').read_text())
        for record in registry['datasets']['t2_agenticflict']['records']:
            record_file(record['record']['path'], 'provenance_record_path')

        def absolute_strings(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if isinstance(key, str) and key.startswith(str(PROJECT) + '/'):
                        yield key
                    yield from absolute_strings(item)
            elif isinstance(value, list):
                for item in value:
                    yield from absolute_strings(item)
            elif isinstance(value, str) and value.startswith(str(PROJECT) + '/'):
                yield value

        scanned = set()
        closure_rounds = []
        for round_index in range(12):
            candidates = set()
            for row in list(manifest_rows):
                rel = row['path']
                if rel in scanned or not rel.endswith(('.json', '.jsonl')):
                    continue
                scanned.add(rel)
                path = COLD / rel
                try:
                    if rel.endswith('.json'):
                        objects = [json.loads(path.read_text())]
                    else:
                        objects = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                for obj in objects:
                    for value in absolute_strings(obj):
                        absolute = Path(value)
                        try:
                            rel_target = absolute.relative_to(PROJECT).as_posix()
                        except ValueError:
                            continue
                        if absolute.exists():
                            candidates.add(rel_target)
            added = []
            for rel_target in sorted(candidates):
                target = PROJECT / rel_target
                if target.is_file():
                    before = len(manifest_rows)
                    record_file(rel_target, 'recursive_absolute_path_closure')
                    if len(manifest_rows) > before:
                        added.append(rel_target)
                elif target.is_dir():
                    # Directory paths in historical rows are normally already under
                    # an included result root. Copy only unrepresented directories.
                    for path in sorted(target.rglob('*')):
                        if path.is_file():
                            rel_file = path.relative_to(PROJECT).as_posix()
                            if rel_file not in manifest_seen:
                                record_file(rel_file, 'recursive_absolute_directory_closure')
                                added.append(rel_file)
            closure_rounds.append({'round': round_index + 1, 'added': len(added)})
            if not candidates:
                break
        else:
            raise RuntimeError('dependency closure did not converge')
        manifest_path = OUT / 'DEPENDENCY_MANIFEST.jsonl'
        manifest_path.write_text(''.join(json.dumps(r, sort_keys=True) + '\n' for r in manifest_rows), encoding='utf-8')
        report['dependencies'] = {
            'initial_roots': FIXTURE_ROOTS, 'initial_files': FIXTURE_FILES,
            'files': len(manifest_rows), 'bytes': sum(r['bytes'] for r in manifest_rows),
            'closure_rounds': closure_rounds, 'manifest': str(manifest_path),
            'manifest_sha256': sha(manifest_path),
        }
        save()

        default = cold_experiments / 'cfs/symbol/symbol_diff.py'
        new_default = str(default)
        pattern = re.compile(r'"(/[^"\n]+/experiments/cfs/symbol/symbol_diff\.py)"')
        builds = []
        replacements = {}
        sources = sorted((cold_experiments / 'cfs').rglob('*.c')) + sorted((cold_experiments / 'tests').rglob('*.c'))
        for source in sources:
            before_text = source.read_text()
            matches = sorted(set(pattern.findall(before_text)))
            if not matches:
                continue
            binary = source.with_suffix('.so')
            old_source, old_binary = sha(source), sha(binary)
            text = before_text
            for old in matches:
                text = text.replace('"' + old + '"', '"' + new_default + '"')
            source.write_text(text)
            proc = base.run_logged(['gcc', '-shared', '-fPIC', '-O2', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                                    '-o', str(binary), str(source), '-ldl'],
                                   logs / ('build-' + source.stem + '.log'), timeout=120)
            new_source, new_binary = sha(source), sha(binary)
            replacements[old_source] = new_source
            replacements[old_binary] = new_binary
            data = binary.read_bytes()
            builds.append({'source': source.relative_to(COLD).as_posix(),
                           'original_source_sha256': old_source, 'cold_source_sha256': new_source,
                           'original_binary_sha256': old_binary, 'cold_binary_sha256': new_binary,
                           'returncode': proc['returncode'],
                           'warnings': sum('warning:' in x for x in proc['stderr'].splitlines()),
                           'old_default_absent': all(x.encode() not in data for x in matches),
                           'new_default_present': new_default.encode() in data,
                           'old_embedded_defaults': matches, 'new_default': new_default})
        report['c_rebuilds'] = builds
        report['c_rebuilds_passed'] = len(builds) == 8 and all(
            b['returncode'] == 0 and b['warnings'] == 0 and b['old_default_absent'] and b['new_default_present'] for b in builds)
        changed = []
        replacement_count = 0
        for base_name in ('pipeline', 'tests'):
            for path in sorted((cold_experiments / base_name).rglob('*.py')):
                rel = path.relative_to(COLD).as_posix()
                if rel.startswith(EXCLUDED_PREFIXES):
                    continue
                before = path.read_text()
                after = before
                for old, new in sorted(replacements.items()):
                    count = after.count(old)
                    if count:
                        after = after.replace(old, new)
                        replacement_count += count
                if after != before:
                    path.write_text(after)
                    changed.append(rel)
        report['hash_anchor_relocation'] = {'replacement_count': replacement_count, 'changed_files': changed}
        report['default_differ_sha256'] = sha(default)
        report['default_matches_ack5'] = sha(default) == EXPECTED_ACK5
        save()

        env = dict(os.environ)
        for key in ('WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'):
            env.pop(key, None)
        env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONHASHSEED='0', PYTHONNOUSERSITE='1')
        suite = base.run_logged(isolated(cold_experiments,
            ['-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test*.py', '-t', '.']),
            OUT / 'cold-full-suite.log', env=env, timeout=900)
        match = re.search(r'Ran (\d+) tests in ([0-9.]+)s', suite['stderr'])
        suite.update(tests_run=int(match.group(1)) if match else None,
                     ok_marker=bool(re.search(r'^OK$', suite['stderr'], re.MULTILINE)),
                     failed_markers=len(re.findall(r'^(FAIL|ERROR):', suite['stderr'], re.MULTILINE)),
                     environment_removed=['WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'])
        suite['passed'] = suite['returncode'] == 0 and suite['tests_run'] == 299 and suite['ok_marker']
        report['suite'] = suite
        save()

        helper = COLD / 'cold_default_probe_runner.py'
        helper.write_text(r'''import json, sys
from pathlib import Path
root = Path(sys.argv[1]); sys.path.insert(0, str(root / 'experiments'))
from pipeline import ast_source_propagation as sp
sp.OLD_DEFAULT = sys.argv[2]
cases = [
 ('body-only-admit','def api(a, b):\n    return a + b\n','def api(a, b):\n    return a + b + 0\n','admit'),
 ('added-parameter-deny','def api(a, b):\n    return a + b\n','def api(a, b, c):\n    return a + b + c\n','deny'),
 ('parse-error-fails-closed','def api(a, b):\n    return a + b\n','def api(a, b:\n    return a + b\n','deny')]
print(json.dumps([sp.default_probe(root, root/'cold-probes'/n, n, b, a, e, True) for n,b,a,e in cases]))
''')
        old_default = builds[0]['old_embedded_defaults'][0]
        probe = base.run_logged(isolated(cold_experiments, [str(helper), str(COLD), old_default]),
                                OUT / 'cold-default-probes.log', env=env, timeout=180)
        try:
            probes = json.loads(probe['stdout'].strip())
        except Exception:
            probes = []
        report['default_probes'] = probes
        report['default_probe_process'] = {k: v for k, v in probe.items() if k not in ('stdout', 'stderr')}
        report['default_probes_passed'] = len(probes) == 3 and all(p.get('passed') for p in probes)
        report['frozen_anchors_after'] = {rel: sha(PROJECT / rel) for rel in base.FROZEN}
        report['frozen_anchors_unchanged'] = report['frozen_anchors_after'] == base.FROZEN
        report['self_contained_source_only_claimed'] = False
        report['explicit_fixture_closure_cold_reproduction_passed'] = bool(
            report['c_rebuilds_passed'] and report['default_matches_ack5'] and suite['passed']
            and report['default_probes_passed'] and report['frozen_anchors_unchanged'])
        report['status'] = 'passed' if report['explicit_fixture_closure_cold_reproduction_passed'] else 'failed'
        report['evidence_boundary'] = (
            'cold-source plus explicitly manifested historical fixtures; not a source-only self-contained bundle, '
            'not promotion, not surrogate/replay/simulation/real-Agent evidence')
        report['completed_at'] = base.now()
        save()
        print(json.dumps({'status': report['status'], 'dependency_files': len(manifest_rows),
                          'dependency_bytes': report['dependencies']['bytes'],
                          'c_rebuilds_passed': report['c_rebuilds_passed'],
                          'default_probes_passed': report['default_probes_passed'],
                          'explicit_fixture_closure_cold_reproduction_passed': report['explicit_fixture_closure_cold_reproduction_passed'],
                          'suite': {k: suite.get(k) for k in ('returncode', 'tests_run', 'failed_markers', 'ok_marker', 'seconds', 'log_sha256')},
                          'completed_at': report['completed_at']}, indent=2))
        return 0 if report['status'] == 'passed' else 2
    except Exception as exc:
        report.update(status='failed', completed_at=base.now(), error=f'{type(exc).__name__}: {exc}')
        report['frozen_anchors_after'] = {rel: sha(PROJECT / rel) for rel in base.FROZEN}
        report['frozen_anchors_unchanged'] = report['frozen_anchors_after'] == base.FROZEN
        save()
        raise


if __name__ == '__main__':
    raise SystemExit(main())
