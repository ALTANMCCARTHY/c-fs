#!/usr/bin/env python3
"""Run the ACK5 source+fixture archive without importing the original project.

The original absolute project path is used only as a mountpoint and is hidden by
this bundle's read-only fixture tree during the suite and real-write probes.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import sys
import time
import zipfile

BUNDLE = Path(__file__).resolve().parent
MANIFEST_PATH = BUNDLE / 'ACK5_SELF_CONTAINED_MANIFEST.json'
EXPECTED_ORIGINAL_PROJECT = Path('/home/user/Doubao/chats/38458499645828354')
EXPECTED_SOURCE_ZIP = 'eae7497076413ad96ba39c613badba2ff719de335a160bea87370b921e979ccb'
EXPECTED_ACK5 = 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1'
EXPECTED_STABLE = '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4'
EXCLUDED_PREFIXES = (
    'experiments/pipeline/ast_ack', 'experiments/pipeline/ast_contract',
    'experiments/pipeline/ast_decorator', 'experiments/pipeline/ast_nested',
    'experiments/pipeline/ast_indirect', 'experiments/pipeline/ast_source_propagation',
    'experiments/pipeline/package_ast_',
)


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_logged(command: list[str], log: Path, *, env=None, timeout=900) -> dict:
    started = time.perf_counter()
    payload = {'command': command, 'started_at': now(), 'status': 'started'}
    try:
        proc = subprocess.run(command, capture_output=True, text=True, env=env, timeout=timeout)
        payload.update(completed_at=now(), returncode=proc.returncode,
                       stdout=proc.stdout, stderr=proc.stderr, timeout=False)
    except subprocess.TimeoutExpired as exc:
        payload.update(completed_at=now(), returncode=None,
                       stdout=exc.stdout or '', stderr=exc.stderr or '', timeout=True)
    payload['seconds'] = time.perf_counter() - started
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text('COMMAND ' + json.dumps(command) + '\nRETURNCODE ' + str(payload['returncode'])
                   + '\nTIMEOUT ' + str(payload['timeout']) + '\nSTDOUT\n' + str(payload['stdout'])
                   + '\nSTDERR\n' + str(payload['stderr']), encoding='utf-8')
    payload.update(log=str(log), log_sha256=sha(log))
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path,
                        help='New absolute output directory outside the original project and outside this bundle')
    args = parser.parse_args()
    output = args.output.absolute()
    if output.exists():
        raise SystemExit('output already exists; refusing to overwrite: ' + str(output))
    if BUNDLE in output.parents or EXPECTED_ORIGINAL_PROJECT in output.parents:
        raise SystemExit('output must be outside both the extracted bundle and original project')
    output.mkdir(parents=True)
    report_path = output / 'COLD_RUN_REPORT.json'
    logs = output / 'logs'
    logs.mkdir()
    report = {
        'schema': 'ack5-self-contained-source-fixture-cold-run-v2',
        'started_at': now(), 'status': 'in_progress', 'seed': None,
        'randomization': 'frozen tests only; PYTHONHASHSEED=0; no new stochastic experiment',
        'bundle_root': str(BUNDLE), 'bundle_manifest_sha256': sha(MANIFEST_PATH),
        'output_root': str(output), 'fresh_tree': True, 'archive_extraction': True,
        'new_process_full_suite': True, 'source_only_self_contained_claimed': False,
        'new_formal_matrix_writes': 0, 'default_probe_real_writes_planned': 3,
        'ack5_promoted': False, 'real_agent_results': None,
        'versions': {
            'python': sys.version, 'platform': platform.platform(), 'libc': platform.libc_ver(),
            'gcc': subprocess.run(['gcc', '-dumpfullversion'], capture_output=True, text=True).stdout.strip(),
            'unshare': subprocess.run(['unshare', '--version'], capture_output=True, text=True).stdout.strip(),
        },
    }

    def save():
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    save()
    try:
        manifest = json.loads(MANIFEST_PATH.read_text())
        original_project = Path(manifest['original_project_mountpoint'])
        if original_project != EXPECTED_ORIGINAL_PROJECT:
            raise RuntimeError('unexpected original-project mountpoint')
        if not original_project.is_dir():
            raise RuntimeError('required mountpoint does not exist: ' + str(original_project))
        rows = manifest['files']
        expected_files = {r['path'] for r in rows} | {MANIFEST_PATH.name}
        actual_files = {p.relative_to(BUNDLE).as_posix() for p in BUNDLE.rglob('*') if p.is_file()}
        mismatches = []
        for row in rows:
            path = BUNDLE / row['path']
            if not path.is_file() or path.stat().st_size != row['bytes'] or sha(path) != row['sha256']:
                mismatches.append(row['path'])
        report['bundle_payload_verification'] = {
            'payload_files': len(rows), 'expected_files_including_manifest': len(expected_files),
            'actual_files': len(actual_files), 'missing_or_hash_mismatches': mismatches,
            'unexpected_or_missing_files': sorted(actual_files ^ expected_files),
            'passed': not mismatches and actual_files == expected_files,
        }
        if not report['bundle_payload_verification']['passed']:
            raise RuntimeError('extracted bundle payload verification failed')
        save()

        fixture_manifest_path = BUNDLE / 'FIXTURE_ALIAS_MANIFEST.jsonl'
        fixture_rows = [json.loads(x) for x in fixture_manifest_path.read_text().splitlines() if x]
        fixture_root = BUNDLE / 'fixtures'
        if len(fixture_rows) != 132262 or sha(fixture_manifest_path) != manifest['fixture_manifest_sha256']:
            raise RuntimeError('fixture manifest count or hash mismatch')
        if sha(fixture_root / 'experiments/cfs/symbol/symbol_diff.py') != EXPECTED_STABLE:
            raise RuntimeError('fixture stable default mismatch')

        def fixture_mismatches():
            bad = []
            for row in fixture_rows:
                path = fixture_root / row['path']
                if not path.is_file() or path.stat().st_size != row['bytes'] or sha(path) != row['sha256']:
                    bad.append(row['path'])
            return bad

        # The whole-payload pass above has just verified these exact fixture bytes.
        # Reuse that pass instead of immediately reading all 132,262 files twice.
        pre = []
        report['fixture_alias'] = {
            'files': len(fixture_rows), 'bytes': sum(r['bytes'] for r in fixture_rows),
            'manifest_sha256': sha(fixture_manifest_path), 'pre_suite_mismatches': pre,
            'pre_verification_reused_from_bundle_payload': True,
            'stable_default_sha256': sha(fixture_root / 'experiments/cfs/symbol/symbol_diff.py'),
        }
        if pre:
            raise RuntimeError('fixture mismatch before cold run')
        save()

        source_zip = BUNDLE / 'source/ACK5_INTEGRATED_SOURCE.zip'
        if sha(source_zip) != EXPECTED_SOURCE_ZIP:
            raise RuntimeError('integrated source ZIP anchor mismatch')
        cold = output / 'cold'
        cold.mkdir()
        # A source-only overlay is insufficient: the historical suite also needs
        # frozen results, configs, assets, provenance and repository metadata.
        # Materialize an independent full runtime from this archive, hashing each
        # copied payload, then overlay the ACK5 integrated source below.
        fixture_by_path = {r['path']: r for r in fixture_rows}
        copied = set()
        materialization_mismatches = []
        directory_count = 0
        for dirpath, dirnames, filenames in os.walk(fixture_root):
            source_dir = Path(dirpath)
            relative_dir = source_dir.relative_to(fixture_root)
            (cold / relative_dir).mkdir(parents=True, exist_ok=True)
            directory_count += 1
            for name in filenames:
                src = source_dir / name
                rel = src.relative_to(fixture_root).as_posix()
                row = fixture_by_path.get(rel)
                if row is None:
                    materialization_mismatches.append(rel + ':unexpected')
                    continue
                dst = cold / rel
                h = hashlib.sha256()
                size = 0
                with src.open('rb') as input_file, dst.open('wb') as output_file:
                    for block in iter(lambda: input_file.read(1024 * 1024), b''):
                        h.update(block)
                        size += len(block)
                        output_file.write(block)
                if size != row['bytes'] or h.hexdigest() != row['sha256']:
                    materialization_mismatches.append(rel)
                copied.add(rel)
        missing_materialization = sorted(set(fixture_by_path) - copied)
        materialization_passed = not materialization_mismatches and not missing_materialization and copied == set(fixture_by_path)
        report['cold_fixture_materialization'] = {
            'files': len(copied), 'bytes': sum(r['bytes'] for r in fixture_rows),
            'directories_including_empty': directory_count, 'mismatches': materialization_mismatches,
            'missing': missing_materialization, 'passed': materialization_passed,
            'method': 'independent streaming copy with per-file length and SHA-256 verification before ACK5 overlay',
        }
        if not materialization_passed:
            raise RuntimeError('full frozen runtime materialization failed')
        (cold / 'FROZEN_FIXTURE_ALIAS_MARKER.json').unlink(missing_ok=True)
        extraction = {}
        with zipfile.ZipFile(source_zip) as zf:
            infos = zf.infolist()
            source_manifest = json.loads(zf.read('ACK5_INTEGRATED_SOURCE_MANIFEST.json'))
            source_rows = source_manifest['files']
            names = {i.filename for i in infos}
            expected_names = {r['path'] for r in source_rows} | {'ACK5_INTEGRATED_SOURCE_MANIFEST.json'}
            safe = all(not PurePosixPath(i.filename).is_absolute()
                       and '..' not in PurePosixPath(i.filename).parts
                       and ((i.external_attr >> 16) & 0o170000) != 0o120000 for i in infos)
            crc_ok = zf.testzip() is None
            member_hashes = all(sha_bytes(zf.read(r['path'])) == r['sha256'] for r in source_rows)
            extraction.update(members=len(infos), payload_members=len(source_rows),
                              safe_members=safe, crc_passed=crc_ok,
                              member_hashes_passed=member_hashes)
            if names != expected_names or not safe or not crc_ok or not member_hashes:
                raise RuntimeError('source ZIP safety, CRC, membership, or hash failure')
            zf.extractall(cold)
        extraction['extracted_hashes_passed'] = all(sha(cold / r['path']) == r['sha256'] for r in source_rows)
        if not extraction['extracted_hashes_passed']:
            raise RuntimeError('extracted source hash mismatch')
        report['source_zip'] = {'path': 'source/ACK5_INTEGRATED_SOURCE.zip',
                                'sha256': sha(source_zip), 'extraction': extraction,
                                'overlay_on_independently_materialized_frozen_runtime': True}
        cold_experiments = cold / 'experiments'
        (cold_experiments / 'results').mkdir(exist_ok=True)
        (cold_experiments / 'campaign/logs').mkdir(parents=True, exist_ok=True)
        (cold / 'COLD_ORIGIN_MARKER.json').write_text(json.dumps({
            'role': 'ACK5_integrated_code_and_runtime', 'source': 'archive_member_only'}) + '\n')
        fixture_link = cold_experiments / 'results/verdict_audit_append'
        if fixture_link.is_symlink() or fixture_link.exists():
            if fixture_link.is_dir() and not fixture_link.is_symlink():
                shutil.rmtree(fixture_link)
            else:
                fixture_link.unlink()
        link_target = original_project / 'experiments/results/verdict_audit_append'
        fixture_link.symlink_to(link_target, target_is_directory=True)
        report['declared_fixture_symlinks'] = [{
            'path': str(fixture_link), 'target_text': str(link_target),
            'namespace_resolution': str(fixture_root / 'experiments/results/verdict_audit_append'),
            'production_converter_modified': False, 'outside_root_guard_relaxed': False,
        }]
        save()

        default = cold_experiments / 'cfs/symbol/symbol_diff.py'
        if sha(default) != EXPECTED_ACK5:
            raise RuntimeError('cold default is not ACK5')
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
            proc = run_logged(['gcc', '-shared', '-fPIC', '-O2', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                               '-o', str(binary), str(source), '-ldl'],
                              logs / ('build-' + source.stem + '.log'), timeout=120)
            new_source, new_binary = sha(source), sha(binary)
            replacements[old_source] = new_source
            replacements[old_binary] = new_binary
            data = binary.read_bytes()
            builds.append({
                'source': source.relative_to(cold).as_posix(),
                'original_source_sha256': old_source, 'cold_source_sha256': new_source,
                'original_binary_sha256': old_binary, 'cold_binary_sha256': new_binary,
                'returncode': proc['returncode'],
                'warnings': sum('warning:' in x for x in proc['stderr'].splitlines()),
                'old_embedded_defaults': matches, 'new_default': new_default,
                'old_default_absent': all(x.encode() not in data for x in matches),
                'new_default_present': new_default.encode() in data,
                'stable_default_absent': str(original_project / 'experiments/cfs/symbol/symbol_diff.py').encode() not in data,
                'build_log_sha256': proc['log_sha256'],
            })
        report['c_rebuilds'] = builds
        report['c_rebuilds_passed'] = len(builds) == 8 and all(
            b['returncode'] == 0 and b['warnings'] == 0 and b['old_default_absent']
            and b['new_default_present'] and b['stable_default_absent'] for b in builds)
        changed = []
        replacement_count = 0
        for base_name in ('pipeline', 'tests'):
            for path in sorted((cold_experiments / base_name).rglob('*.py')):
                rel = path.relative_to(cold).as_posix()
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
        report['default_matches_ack5'] = sha(default) == EXPECTED_ACK5
        save()

        shell = '''set -euo pipefail
mount --bind "$1" "$2"
mount -o remount,bind,ro "$2"
test -f "$2/FROZEN_FIXTURE_ALIAS_MARKER.json"
test "$(readlink "$3/results/verdict_audit_append")" = "$2/experiments/results/verdict_audit_append"
cd "$3"
exec "$4" "${@:5}"
'''
        def isolated(python_args):
            return ['unshare', '--user', '--map-root-user', '--mount', 'bash', '-c', shell,
                    'ack5-self-contained-cold', str(fixture_root), str(original_project),
                    str(cold_experiments), sys.executable] + python_args

        env = dict(os.environ)
        for key in ('WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'):
            env.pop(key, None)
        env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONHASHSEED='0', PYTHONNOUSERSITE='1')
        suite = run_logged(isolated(['-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test*.py', '-t', '.']),
                           logs / 'cold-full-suite.log', env=env, timeout=900)
        match = re.search(r'Ran (\d+) tests in ([0-9.]+)s', suite['stderr'])
        suite.update(tests_run=int(match.group(1)) if match else None,
                     ok_marker=bool(re.search(r'^OK$', suite['stderr'], re.M)),
                     failed_markers=len(re.findall(r'^(FAIL|ERROR):', suite['stderr'], re.M)),
                     environment_removed=['WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'])
        suite['passed'] = suite['returncode'] == 0 and suite['tests_run'] == 299 and suite['ok_marker']
        report['suite'] = suite
        save()

        helper = cold / 'cold_default_probe_runner.py'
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
        probe = run_logged(isolated([str(helper), str(cold), builds[0]['old_embedded_defaults'][0]]),
                           logs / 'cold-default-probes.log', env=env, timeout=180)
        try:
            probes = json.loads(probe['stdout'].strip())
        except Exception:
            probes = []
        report['default_probes'] = probes
        report['default_probe_process'] = {k: v for k, v in probe.items() if k not in ('stdout', 'stderr')}
        report['default_probes_passed'] = len(probes) == 3 and all(p.get('passed') for p in probes)
        post = fixture_mismatches()
        report['fixture_alias']['post_suite_mismatches'] = post
        report['fixture_alias_unchanged'] = not post
        report['original_project_access'] = 'mountpoint only; original project hidden by the bundle fixture tree during suite and probes'
        passed = bool(report['bundle_payload_verification']['passed'] and report['cold_fixture_materialization']['passed']
                      and extraction['extracted_hashes_passed']
                      and report['c_rebuilds_passed'] and report['default_matches_ack5'] and suite['passed']
                      and report['default_probes_passed'] and report['fixture_alias_unchanged'])
        report['source_plus_declared_fixtures_self_contained_claimed'] = passed
        report['status'] = 'passed' if passed else 'failed'
        report['evidence_boundary'] = ('actual archive extraction and fresh two-tree cold run with declared frozen fixtures; '
                                       'not source-only, not a new formal matrix, not promotion, not a timing-root-cause fix, '
                                       'and not surrogate/replay/simulation/real-Agent evidence')
        report['completed_at'] = now()
        save()
        print(json.dumps({'status': report['status'], 'tests_run': suite['tests_run'],
                          'failed_markers': suite['failed_markers'], 'suite_seconds': suite['seconds'],
                          'c_rebuilds_passed': report['c_rebuilds_passed'],
                          'default_probes_passed': report['default_probes_passed'],
                          'fixture_alias_unchanged': report['fixture_alias_unchanged'],
                          'source_plus_declared_fixtures_self_contained_claimed': passed,
                          'report': str(report_path), 'report_sha256': sha(report_path)}, indent=2))
        return 0 if passed else 2
    except Exception as exc:
        report.update(status='failed', completed_at=now(), error=f'{type(exc).__name__}: {exc}')
        save()
        raise


if __name__ == '__main__':
    raise SystemExit(main())
