#!/usr/bin/env python3
"""Cold-unpack and independently exercise the ACK5 integrated-source ZIP.

The original project is hidden by a read-only empty bind mount during tests and
real writes. Only ZIP members plus empty runtime output directories are supplied.
This runner deliberately preserves a failed self-containment result rather than
silently linking frozen external fixtures into the cold tree.
"""
from __future__ import annotations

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

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
OUT = ROOT / 'results/ast_ack5_cold_reproduction/attempt01'
ZIP = ROOT / 'results/ast_source_propagation_ack5/ACK5_INTEGRATED_SOURCE.zip'
PROPAGATION = ROOT / 'results/ast_source_propagation_ack5/PROPAGATION_REPORT.json'
AUDIT = ROOT / 'results/ast_source_propagation_ack5/audit.json'
COLD = Path('/tmp/ack5-integrated-source-cold-attempt01')
MASK = Path('/tmp/ack5-cold-empty-mask-attempt01')
EXPECTED_ZIP = 'eae7497076413ad96ba39c613badba2ff719de335a160bea87370b921e979ccb'
EXPECTED_ACK5 = 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1'
FROZEN = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack5.py': EXPECTED_ACK5,
    'experiments/results/ast_source_propagation_ack5/ACK5_INTEGRATED_SOURCE.zip': EXPECTED_ZIP,
    'experiments/results/ast_source_propagation_ack5/PROPAGATION_REPORT.json': '3169f53e8899f35e595ce86a553e5ca194ef2cc013eec584fcc92cb6ee7699f1',
    'experiments/results/ast_source_propagation_ack5/audit.json': '8cfedf37593746ccbdcb97704773fb17a659fabc887c585ab475e053ca1052fc',
    'paper/main.pdf': 'c4aa63a4239cbbcdb006df0603911b464a8465804edef45eb9abb906dd15af61',
    'paper/main.tex': '5e4f8485f736ac736c264aafe9dbdadb3903e6b382a3ddf6d2d51fa585e343e8',
    '论文初稿_零配合多Agent写时协调.md': 'bfd1e5aedbb524586b9b9395e2d3647a017883b59ccd944988239144ac7cafee',
}
EXCLUDED_PREFIXES = (
    'experiments/pipeline/ast_ack', 'experiments/pipeline/ast_contract',
    'experiments/pipeline/ast_decorator', 'experiments/pipeline/ast_nested',
    'experiments/pipeline/ast_indirect', 'experiments/pipeline/ast_source_propagation',
    'experiments/pipeline/package_ast_',
)


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(path: Path) -> str:
    return digest_bytes(Path(path).read_bytes())


def run_logged(command: list[str], log: Path, *, env=None, cwd=None, timeout=900) -> dict:
    started = time.perf_counter()
    started_at = now()
    try:
        proc = subprocess.run(command, capture_output=True, text=True, env=env, cwd=cwd, timeout=timeout)
        payload = {
            'command': command, 'started_at': started_at, 'completed_at': now(),
            'returncode': proc.returncode, 'stdout': proc.stdout, 'stderr': proc.stderr,
            'seconds': time.perf_counter() - started, 'timeout': False,
        }
    except subprocess.TimeoutExpired as exc:
        payload = {
            'command': command, 'started_at': started_at, 'completed_at': now(),
            'returncode': None, 'stdout': exc.stdout or '', 'stderr': exc.stderr or '',
            'seconds': time.perf_counter() - started, 'timeout': True,
        }
    log.parent.mkdir(parents=True, exist_ok=True)
    text = ('COMMAND ' + json.dumps(command) + '\nRETURNCODE ' + str(payload['returncode'])
            + '\nTIMEOUT ' + str(payload['timeout']) + '\nSTDOUT\n' + payload['stdout']
            + '\nSTDERR\n' + payload['stderr'])
    log.write_text(text, encoding='utf-8')
    payload.update(log=str(log), log_sha256=digest(log))
    return payload


def isolated_command(cold_experiments: Path, python_args: list[str]) -> list[str]:
    shell = '''set -euo pipefail
mount --bind "$1" "$2"
mount -o remount,bind,ro "$2"
cd "$3"
exec "$4" "${@:5}"
'''
    return ['unshare', '--user', '--map-root-user', '--mount', 'bash', '-c', shell,
            'ack5-cold-suite', str(MASK), str(PROJECT), str(cold_experiments), sys.executable] + python_args


def main() -> int:
    if OUT.exists() or COLD.exists():
        raise SystemExit('attempt output or cold tree already exists; refusing to overwrite')
    OUT.mkdir(parents=True)
    COLD.mkdir()
    MASK.mkdir()
    (MASK / 'ORIGINAL_PROJECT_MUST_NOT_BE_READ').write_text('masked original project\n')
    logs = OUT / 'logs'
    logs.mkdir()
    frozen_before = {rel: digest(PROJECT / rel) for rel in FROZEN}
    if frozen_before != FROZEN:
        raise SystemExit('frozen anchor mismatch before cold reproduction')
    report = {
        'schema': 'ack5-integrated-source-cold-reproduction-v1',
        'started_at': now(), 'status': 'in_progress', 'seed': None,
        'randomization': 'no new stochastic experiment; PYTHONHASHSEED=0; discovered tests retain their own frozen designs',
        'source_zip': str(ZIP), 'source_zip_sha256': digest(ZIP),
        'cold_root': str(COLD), 'original_project_masked': str(PROJECT),
        'empty_mask': str(MASK), 'out': str(OUT),
        'inputs': 'ZIP bytes only, plus empty results/campaign output directories and this external orchestration runner',
        'frozen_anchors_before': frozen_before, 'new_formal_matrix_writes': 0,
        'ack5_promoted': False, 'real_agent_results': None,
        'versions': {
            'python': sys.version, 'platform': platform.platform(), 'libc': platform.libc_ver(),
            'gcc': subprocess.run(['gcc', '-dumpfullversion'], capture_output=True, text=True).stdout.strip(),
            'unshare': subprocess.run(['unshare', '--version'], capture_output=True, text=True).stdout.strip(),
        },
    }

    def save() -> None:
        (OUT / 'COLD_REPRODUCTION_REPORT.json').write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    save()
    try:
        extraction = {'members': 0, 'payload_members': 0, 'crc_passed': False,
                      'member_hashes_passed': False, 'safe_members': False}
        with zipfile.ZipFile(ZIP) as zf:
            infos = zf.infolist()
            extraction['members'] = len(infos)
            extraction['crc_passed'] = zf.testzip() is None
            manifest = json.loads(zf.read('ACK5_INTEGRATED_SOURCE_MANIFEST.json'))
            rows = manifest['files']
            extraction['payload_members'] = len(rows)
            names = {i.filename for i in infos}
            expected_names = {r['path'] for r in rows} | {'ACK5_INTEGRATED_SOURCE_MANIFEST.json'}
            extraction['safe_members'] = all(
                not PurePosixPath(i.filename).is_absolute()
                and '..' not in PurePosixPath(i.filename).parts
                and not (i.external_attr >> 16) & 0o120000 == 0o120000
                for i in infos)
            if names != expected_names or not extraction['safe_members'] or not extraction['crc_passed']:
                raise RuntimeError('unsafe, incomplete, or CRC-failed source ZIP')
            extraction['member_hashes_passed'] = all(
                digest_bytes(zf.read(r['path'])) == r['sha256'] for r in rows)
            if not extraction['member_hashes_passed']:
                raise RuntimeError('source ZIP member hash mismatch')
            zf.extractall(COLD)
        cold_experiments = COLD / 'experiments'
        extracted_manifest = {r['path']: r for r in rows}
        extraction['extracted_hashes_passed'] = all(
            digest(COLD / rel) == row['sha256'] for rel, row in extracted_manifest.items())
        extraction['symlinks_after_extract'] = [str(p) for p in COLD.rglob('*') if p.is_symlink()]
        (cold_experiments / 'results').mkdir()
        (cold_experiments / 'campaign/logs').mkdir(parents=True)
        report['extraction'] = extraction
        report['runtime_scaffold'] = ['experiments/results/', 'experiments/campaign/logs/']
        save()

        default = cold_experiments / 'cfs/symbol/symbol_diff.py'
        new_default = str(default)
        old_default_pattern = re.compile(r'"(/[^"\n]+/experiments/cfs/symbol/symbol_diff\.py)"')
        builds = []
        replacements = {}
        sources = sorted((cold_experiments / 'cfs').rglob('*.c')) + sorted((cold_experiments / 'tests').rglob('*.c'))
        for source in sources:
            before_text = source.read_text(encoding='utf-8')
            matches = sorted(set(old_default_pattern.findall(before_text)))
            if not matches:
                continue
            binary = source.with_suffix('.so')
            old_source_sha = digest(source)
            old_binary_sha = digest(binary)
            old_binary = binary.read_bytes()
            after_text = before_text
            for old_default in matches:
                after_text = after_text.replace('"' + old_default + '"', '"' + new_default + '"')
            source.write_text(after_text, encoding='utf-8')
            command = ['gcc', '-shared', '-fPIC', '-O2', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                       '-o', str(binary), str(source), '-ldl']
            proc = run_logged(command, logs / ('build-' + source.stem + '.log'), timeout=120)
            new_binary = binary.read_bytes() if binary.exists() else b''
            new_source_sha = digest(source)
            new_binary_sha = digest(binary) if binary.exists() else None
            replacements[old_source_sha] = new_source_sha
            replacements[old_binary_sha] = new_binary_sha
            builds.append({
                'source': source.relative_to(COLD).as_posix(), 'binary': binary.relative_to(COLD).as_posix(),
                'old_embedded_defaults': matches, 'new_embedded_default': new_default,
                'original_source_sha256': old_source_sha, 'cold_source_sha256': new_source_sha,
                'original_binary_sha256': old_binary_sha, 'cold_binary_sha256': new_binary_sha,
                'returncode': proc['returncode'],
                'warnings': sum('warning:' in line for line in proc['stderr'].splitlines()),
                'old_default_absent_from_binary': all(x.encode() not in new_binary for x in matches),
                'new_default_present_in_binary': new_default.encode() in new_binary,
                'original_stable_default_absent': str(ROOT / 'cfs/symbol/symbol_diff.py').encode() not in new_binary,
                'old_binary_replaced': new_binary != old_binary,
                'build_log_sha256': proc['log_sha256'],
            })
        report['c_rebuilds'] = builds
        report['c_rebuilds_passed'] = (len(builds) == 8 and all(
            b['returncode'] == 0 and b['warnings'] == 0 and b['old_default_absent_from_binary']
            and b['new_default_present_in_binary'] and b['original_stable_default_absent'] for b in builds))
        save()

        changed = []
        replacement_count = 0
        for base in ('pipeline', 'tests'):
            for path in sorted((cold_experiments / base).rglob('*.py')):
                rel = path.relative_to(COLD).as_posix()
                if rel.startswith(EXCLUDED_PREFIXES):
                    continue
                before = path.read_text(encoding='utf-8')
                after = before
                counts = {}
                for old, new in sorted(replacements.items()):
                    if new is None:
                        continue
                    count = after.count(old)
                    if count:
                        after = after.replace(old, new)
                        counts[old] = {'new_sha256': new, 'replacements': count}
                if after != before:
                    path.write_text(after, encoding='utf-8')
                    changed.append({'path': rel, 'before_sha256': digest_bytes(before.encode()),
                                    'after_sha256': digest_bytes(after.encode()), 'hashes': counts})
                    replacement_count += sum(x['replacements'] for x in counts.values())
        report['hash_anchor_relocation'] = {
            'replacement_count': replacement_count, 'changed_files': changed,
            'excluded_prefixes': list(EXCLUDED_PREFIXES),
        }
        report['default_differ_sha256'] = digest(default)
        report['default_matches_ack5'] = digest(default) == EXPECTED_ACK5
        save()

        env = dict(os.environ)
        for key in ('WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'):
            env.pop(key, None)
        env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONHASHSEED='0', PYTHONNOUSERSITE='1')
        suite_command = isolated_command(cold_experiments, ['-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test*.py', '-t', '.'])
        suite = run_logged(suite_command, OUT / 'cold-full-suite.log', env=env, timeout=900)
        match = re.search(r'Ran (\d+) tests in ([0-9.]+)s', suite['stderr'])
        suite.update({
            'tests_run': int(match.group(1)) if match else None,
            'ok_marker': bool(re.search(r'^OK$', suite['stderr'], re.MULTILINE)),
            'failed_markers': len(re.findall(r'^(FAIL|ERROR):', suite['stderr'], re.MULTILINE)),
            'injection': None, 'environment_removed': ['WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'],
            'original_project_mount': 'original project hidden by an empty read-only bind mount',
        })
        suite['passed'] = (suite['returncode'] == 0 and suite['tests_run'] == 299 and suite['ok_marker'])
        report['suite'] = suite
        save()

        helper = COLD / 'cold_default_probe_runner.py'
        helper.write_text(r'''import json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'experiments'))
from pipeline import ast_source_propagation as sp
sp.OLD_DEFAULT = sys.argv[2]
cases = [
    ('body-only-admit', 'def api(a, b):\n    return a + b\n', 'def api(a, b):\n    return a + b + 0\n', 'admit'),
    ('added-parameter-deny', 'def api(a, b):\n    return a + b\n', 'def api(a, b, c):\n    return a + b + c\n', 'deny'),
    ('parse-error-fails-closed', 'def api(a, b):\n    return a + b\n', 'def api(a, b:\n    return a + b\n', 'deny'),
]
rows = [sp.default_probe(root, root / 'cold-probes' / name, name, before, after, expected, True)
        for name, before, after, expected in cases]
print(json.dumps(rows))
''', encoding='utf-8')
        old_default = builds[0]['old_embedded_defaults'][0] if builds else str(ROOT / 'cfs/symbol/symbol_diff.py')
        probe_command = isolated_command(cold_experiments, [str(helper), str(COLD), old_default])
        probe_run = run_logged(probe_command, OUT / 'cold-default-probes.log', env=env, timeout=180)
        try:
            probes = json.loads(probe_run['stdout'].strip())
        except Exception:
            probes = []
        report['default_probes'] = probes
        report['default_probe_process'] = {k: v for k, v in probe_run.items() if k not in ('stdout', 'stderr')}
        report['default_probes_passed'] = len(probes) == 3 and all(p.get('passed') for p in probes)
        report['original_project_access_evidence'] = {
            'suite_used_mask': True, 'probes_used_mask': True,
            'mask_sentinel_only': True,
            'absolute_original_reads_expected_to_fail': True,
        }
        report['frozen_anchors_after'] = {rel: digest(PROJECT / rel) for rel in FROZEN}
        report['frozen_anchors_unchanged'] = report['frozen_anchors_after'] == FROZEN
        report['self_contained_cold_reproduction_claimed'] = bool(
            extraction['extracted_hashes_passed'] and report['c_rebuilds_passed']
            and report['default_matches_ack5'] and suite['passed']
            and report['default_probes_passed'] and report['frozen_anchors_unchanged'])
        report['status'] = 'passed' if report['self_contained_cold_reproduction_claimed'] else 'failed'
        report['failure_classification'] = None if report['status'] == 'passed' else (
            'cold artifact is not self-contained for the discovered 299-test suite; see raw suite errors; '
            'rebuild/probe outcomes are reported separately and are not used to conceal suite failure')
        report['completed_at'] = now()
        report['evidence'] = 'independent cold-unpack mechanism reproduction; not promotion, surrogate, replay, simulation, or real-Agent evidence'
        save()
        print(json.dumps({k: report.get(k) for k in (
            'status', 'source_zip_sha256', 'c_rebuilds_passed', 'default_matches_ack5',
            'self_contained_cold_reproduction_claimed', 'failure_classification', 'completed_at')}, indent=2))
        print(json.dumps({'suite': {k: suite.get(k) for k in (
            'returncode', 'tests_run', 'ok_marker', 'failed_markers', 'passed', 'seconds', 'log_sha256')},
            'default_probes_passed': report['default_probes_passed'],
            'frozen_anchors_unchanged': report['frozen_anchors_unchanged']}, indent=2))
        return 0 if report['status'] == 'passed' else 2
    except Exception as exc:
        report.update(status='failed', completed_at=now(), error=f'{type(exc).__name__}: {exc}')
        report['frozen_anchors_after'] = {rel: digest(PROJECT / rel) for rel in FROZEN}
        report['frozen_anchors_unchanged'] = report['frozen_anchors_after'] == FROZEN
        save()
        raise


if __name__ == '__main__':
    raise SystemExit(main())
