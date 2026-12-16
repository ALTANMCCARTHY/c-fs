#!/usr/bin/env python3
"""Build and validate isolated stable/ACK3 fully propagated source trees.

The ACK3 tree replaces the default symbol_diff.py on disk, rewrites every C
compile-time default to that tree, rebuilds the affected gates, and runs the
complete discovered test suite without SYMBOL_DIFF/WG_SYMBOL_DIFF injection.
The original project is bind-mounted read-only during each suite. Frozen result
fixtures are linked as inputs; new result writes stay in the isolated tree.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
STABLE = ROOT / 'cfs' / 'symbol' / 'symbol_diff.py'
ACK1 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack1.py'
ACK2 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack2.py'
ACK3 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack3.py'
OLD_DEFAULT = str(STABLE)
INVENTORY = ROOT / 'results' / 'ast_decorator_semantics_ack2_compat.json'
FROZEN = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack1.py': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'experiments/cfs/symbol/symbol_diff_ack2.py': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'experiments/cfs/symbol/symbol_diff_ack3.py': '769e9a7bca190944c353424b1f63099d540636589a5650b798ffdc36402a5344',
    'experiments/results/ast_contract_semantics_ack1/runs.jsonl': 'aac301dc1565f75be4cda3e7bc79560ebe0e72d1b38f7e8667288b90d2d08cfc',
    'experiments/results/ast_decorator_semantics_ack2/runs.jsonl': '8cfa12e8c4c149c0d1d763032d9a2a42309dddf71ccfecef3499dfc053f29231',
    'experiments/results/ast_nested_factory_ack3/runs.jsonl': '84b8b1dd998e53c6070dfbc092b86182de4ab5c1255cb8250ae220c331e9672a',
    'paper/main.pdf': '9b685c8f6e3101ca364791381a73e1094f765bcf2a684dbf0904c8f5a76f9d23',
    'paper/main.tex': 'bb354b9793980beaaada30f78354c6c0c16081b61349058e724bc7bb26fd5d53',
    'paper/issta27/main.pdf': '4e6b844eaa8b1c5c4e3afb691ddf554934fcc8232ffa8ef0a63b4853d74f2ec9',
    'paper/sais27/main.pdf': 'ef9af513e6b55139b6f63266b306abf13a0a64f66afb8e734720580b3df80b64',
}
HISTORICAL = {
    'experiments/pipeline/ast_ack2_compat_and_surface.py',
    'experiments/pipeline/ast_contract_semantics.py',
    'experiments/pipeline/ast_contract_semantics_audit.py',
    'experiments/pipeline/ast_contract_semantics_finalize.py',
    'experiments/pipeline/ast_decorator_semantics.py',
    'experiments/pipeline/ast_decorator_semantics_audit.py',
    'experiments/pipeline/package_ast_contract_semantics.py',
    'experiments/cfs/symbol/symbol_diff.py',
    'experiments/cfs/symbol/symbol_diff_ack1.py',
}


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def ignore_copy(_directory, names):
    return {n for n in names if n == '__pycache__' or n.endswith(('.pyc', '.pyo'))}


def classify_reference(path: str, line: str) -> str:
    if path in HISTORICAL:
        return 'frozen_historical_or_definition'
    if path.endswith('.c'):
        return 'compiled_default_binding'
    if '_sha256' in line or 'digest(' in line or path == 'experiments/tests/test_verdict_server_trace.py':
        return 'metadata_binding'
    return 'runtime_default_binding'


def build_inventory_classification() -> dict:
    inventory = json.loads(INVENTORY.read_text(encoding='utf-8'))
    rows = []
    for entry in inventory['propagation_surface']:
        rel = entry['path']
        current_hash = sha(PROJECT / rel)
        if current_hash != entry['sha256']:
            raise RuntimeError(f'propagation inventory source changed: {rel}')
        for match in entry['matches']:
            rows.append({
                'path': rel, 'line': match['line'], 'text': match['text'],
                'source_sha256': current_hash,
                'classification': classify_reference(rel, match['text']),
            })
    counts = {}
    for row in rows:
        counts[row['classification']] = counts.get(row['classification'], 0) + 1
    return {
        'schema': 'ack3-propagation-reference-classification-v1',
        'source_inventory_sha256': sha(INVENTORY),
        'source_files': inventory['propagation_surface_files'],
        'source_references': inventory['propagation_surface_references'],
        'source_hashes_unchanged': True,
        'classification_counts': counts,
        'rows': rows,
        'policy': {
            'runtime_default_binding': 'resolve to the isolated tree default symbol_diff.py; ACK3 bytes only in ACK3 tree',
            'compiled_default_binding': 'rewrite the absolute compile-time default to the isolated tree and rebuild the shared object',
            'metadata_binding': 'report the hash of the isolated default; no frozen result is edited',
            'frozen_historical_or_definition': 'retain as historical reproduction/definition source; not a promoted runtime binding',
        },
    }


def link_frozen_inputs(project_root: Path, output_root: Path) -> None:
    """Create a project-shaped tree with only runtime source dirs copied.

    Read-only bind mounting of PROJECT during tests protects every linked input.
    overlay/results gets per-entry links rather than a whole-directory link so
    temporary test outputs are created locally, never in the original results.
    """
    experiments = project_root / 'experiments'
    experiments.mkdir(parents=True)
    for item in PROJECT.iterdir():
        if item.name == 'experiments':
            continue
        (project_root / item.name).symlink_to(item, target_is_directory=item.is_dir())
    for item in ROOT.iterdir():
        if item.name in {'cfs', 'pipeline', 'tests', 'results'}:
            continue
        (experiments / item.name).symlink_to(item, target_is_directory=item.is_dir())
    for name in ('cfs', 'pipeline', 'tests'):
        shutil.copytree(ROOT / name, experiments / name, ignore=ignore_copy)
    results = experiments / 'results'
    results.mkdir()
    for item in (ROOT / 'results').iterdir():
        if item.resolve() == output_root.resolve():
            continue
        (results / item.name).symlink_to(item, target_is_directory=item.is_dir())


def compile_defaults(project_root: Path, logs: Path, relocate: bool = True) -> list[dict]:
    experiments = project_root / 'experiments'
    new_default = str(experiments / 'cfs' / 'symbol' / 'symbol_diff.py')
    builds = []
    if not relocate:
        return builds
    sources = sorted((experiments / 'cfs').rglob('*.c')) + sorted((experiments / 'tests').rglob('*.c'))
    for source in sources:
        text = source.read_text(encoding='utf-8')
        if OLD_DEFAULT not in text:
            continue
        binary = source.with_suffix('.so')
        original_source_sha256 = sha(source)
        original_binary_sha256 = sha(binary)
        source.write_text(text.replace(OLD_DEFAULT, new_default), encoding='utf-8')
        command = ['gcc', '-shared', '-fPIC', '-O2', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-o', str(binary), str(source), '-ldl']
        started = time.perf_counter()
        proc = subprocess.run(command, capture_output=True, text=True, timeout=120)
        elapsed = time.perf_counter() - started
        log = logs / (source.relative_to(experiments).as_posix().replace('/', '__') + '.log')
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text('COMMAND ' + json.dumps(command) + '\nRETURNCODE ' + str(proc.returncode)
                       + '\nSTDOUT\n' + proc.stdout + '\nSTDERR\n' + proc.stderr, encoding='utf-8')
        binary_bytes = binary.read_bytes() if binary.exists() else b''
        builds.append({
            'source': source.relative_to(project_root).as_posix(),
            'binary': binary.relative_to(project_root).as_posix(),
            'source_sha256': sha(source), 'binary_sha256': sha(binary) if binary.exists() else None,
            'original_source_sha256': original_source_sha256,
            'original_binary_sha256': original_binary_sha256,
            'command': command, 'returncode': proc.returncode, 'seconds': elapsed,
            'warnings': sum('warning:' in line for line in proc.stderr.splitlines()),
            'old_default_absent_from_binary': OLD_DEFAULT.encode() not in binary_bytes,
            'new_default_present_in_binary': new_default.encode() in binary_bytes,
            'build_log': str(log),
        })
        if proc.returncode:
            raise RuntimeError(f'C rebuild failed; see {log}')
    return builds


def propagate_runtime_hash_anchors(project_root: Path, builds: list[dict]) -> dict:
    """Advance only active runtime/test anchors, never historical AST runners."""
    replacements = {sha(STABLE): sha(ACK3)}
    for build in builds:
        replacements[build['original_source_sha256']] = build['source_sha256']
        replacements[build['original_binary_sha256']] = build['binary_sha256']
    excluded_prefixes = (
        'experiments/pipeline/ast_ack', 'experiments/pipeline/ast_contract',
        'experiments/pipeline/ast_decorator', 'experiments/pipeline/ast_nested',
        'experiments/pipeline/ast_indirect', 'experiments/pipeline/ast_source_propagation',
        'experiments/pipeline/package_ast_',
    )
    changed = []
    total = 0
    experiments = project_root / 'experiments'
    for base in ('pipeline', 'tests'):
        for path in sorted((experiments / base).rglob('*.py')):
            rel = path.relative_to(project_root).as_posix()
            if rel.startswith(excluded_prefixes):
                continue
            before = path.read_text(encoding='utf-8')
            after = before
            counts = {}
            for old, new in sorted(replacements.items()):
                count = after.count(old)
                if count:
                    after = after.replace(old, new)
                    counts[old] = {'new_sha256': new, 'replacements': count}
            if after != before:
                path.write_text(after, encoding='utf-8')
                changed.append({'path': rel, 'before_sha256': sha_text(before),
                                'after_sha256': sha_text(after), 'hashes': counts})
                total += sum(v['replacements'] for v in counts.values())
    return {'replacement_count': total, 'changed_files': changed,
            'excluded_prefixes': list(excluded_prefixes),
            'scope': 'active runtime and discovered test anchors only; historical AST reproduction and packaging sources remain byte-frozen'}


def original_runtime_files_unchanged(project_root: Path) -> bool:
    experiments = project_root / 'experiments'
    for base in ('cfs', 'pipeline', 'tests'):
        for source in (ROOT / base).rglob('*'):
            if not source.is_file() or '__pycache__' in source.parts or source.suffix in ('.pyc', '.pyo'):
                continue
            rel = source.relative_to(ROOT)
            target = experiments / rel
            if not target.exists() or sha(source) != sha(target):
                return False
    return True


def run_suite(project_root: Path, log_path: Path) -> dict:
    experiments = project_root / 'experiments'
    env = dict(os.environ)
    for key in ('WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'):
        env.pop(key, None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    shell = '''set -euo pipefail
mount --bind "$1" "$1"
mount -o remount,bind,ro "$1"
cd "$2"
exec "$3" -m unittest discover -s tests -p 'test*.py' -t .
'''
    command = ['unshare', '--user', '--map-root-user', '--mount', 'bash', '-c', shell,
               'propagation-suite', str(PROJECT), str(experiments), sys.executable]
    started = time.perf_counter()
    started_at = now()
    proc = subprocess.run(command, capture_output=True, text=True, env=env, timeout=900)
    elapsed = time.perf_counter() - started
    combined = 'COMMAND ' + json.dumps(command) + '\nRETURNCODE ' + str(proc.returncode) + '\nSTDOUT\n' + proc.stdout + '\nSTDERR\n' + proc.stderr
    log_path.write_text(combined, encoding='utf-8')
    match = re.search(r'Ran (\d+) tests in ([0-9.]+)s', proc.stderr)
    tests_run = int(match.group(1)) if match else None
    ok = bool(re.search(r'^OK$', proc.stderr, re.MULTILINE))
    return {
        'command': command, 'started_at': started_at, 'completed_at': now(),
        'returncode': proc.returncode, 'tests_run': tests_run,
        'ok_marker': ok, 'seconds': elapsed,
        'passed': proc.returncode == 0 and tests_run == 299 and ok,
        'injection': None,
        'environment_removed': ['WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'],
        'original_project_mount': 'bind remounted read-only inside user+mount namespace',
        'log': str(log_path), 'log_sha256': sha(log_path),
    }


RETURNED = '''def api(a, b):
    def inner(x):
        return x + a
    return inner
'''
RETURNED_PARAM = '''def api(a, b):
    def inner(x, y):
        return x + y + a
    return inner
'''
RETURNED_BODY = '''def api(a, b):
    def inner(x):
        return a + x
    return inner
'''


def default_probe(project_root: Path, out: Path, case_name: str, before: str, after: str,
                  expected: str, candidate: bool) -> dict:
    sys.path.insert(0, str(ROOT))
    from pipeline.symbol_gate import _fresh, _lease, _release
    work = Path(_fresh(str(out)))
    target = work / 'contract.py'
    candidate_file = work / 'candidate.py'
    target.write_text(before, encoding='utf-8')
    candidate_file.write_text(after, encoding='utf-8')
    experiments = project_root / 'experiments'
    differ = experiments / 'cfs' / 'symbol' / 'symbol_diff.py'
    gate = experiments / 'cfs' / 'symbol' / 'writegate_symbol.so'
    direct = subprocess.run([sys.executable, str(differ), str(target), str(candidate_file), 'api'],
                            capture_output=True, text=True, timeout=30)
    token = _lease(str(target), symbols='api')
    env = dict(os.environ, WG_AGENT='B', WG_LEASES=str(work / 'leases.tsv'),
               WG_REJECT_DIR=str(work / 'rejects'), WG_LOG=str(work / 'audit.log'),
               LD_PRELOAD=str(gate))
    env.pop('WG_SYMBOL_DIFF', None)
    code = f"with open({str(target)!r}, 'w', encoding='utf-8') as f:\n    f.write({after!r})"
    proc = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                          env=env, cwd=work, timeout=30)
    final = target.read_text(encoding='utf-8')
    observed = 'admit' if final == after else 'deny' if final == before else 'unexpected'
    try:
        direct_payload = json.loads(direct.stdout.strip().splitlines()[-1])
    except Exception:
        direct_payload = {'unparsed_stdout': direct.stdout}
    try:
        _release(str(target), token)
        release_error = None
    except Exception as exc:
        release_error = f'{type(exc).__name__}: {exc}'
    gate_bytes = gate.read_bytes()
    embedded_original = OLD_DEFAULT.encode() in gate_bytes
    embedded_tree = str(differ).encode() in gate_bytes
    default_binding_ok = embedded_tree and not embedded_original if candidate else embedded_original
    return {
        'case': case_name, 'expected': expected, 'candidate_tree': candidate,
        'default_differ': str(differ), 'default_differ_sha256': sha(differ),
        'gate_sha256': sha(gate), 'WG_SYMBOL_DIFF_present': False,
        'gate_embedded_original_default': embedded_original,
        'gate_embedded_tree_default': embedded_tree,
        'default_binding_ok': default_binding_ok,
        'direct_returncode': direct.returncode, 'direct_payload': direct_payload,
        'write_returncode': proc.returncode, 'write_stderr': proc.stderr,
        'before_sha256': sha_text(before), 'after_sha256': sha_text(after),
        'final_sha256': sha_text(final), 'observed': observed,
        'passed': observed == expected and release_error is None and default_binding_ok,
        'release_error': release_error,
        'evidence': 'real LD_PRELOAD write through the rebuilt C compile-time default; no WG_SYMBOL_DIFF override',
    }


def source_manifest(project_root: Path) -> list[dict]:
    experiments = project_root / 'experiments'
    rows = []
    for base in ('cfs', 'pipeline', 'tests'):
        for path in sorted((experiments / base).rglob('*')):
            if not path.is_file() or '__pycache__' in path.parts or path.suffix in ('.pyc', '.pyo'):
                continue
            rows.append({'path': path.relative_to(project_root).as_posix(),
                         'bytes': path.stat().st_size, 'sha256': sha(path)})
    return rows


def write_source_zip(project_root: Path, destination: Path, manifest: list[dict]) -> None:
    experiments = project_root / 'experiments'
    with zipfile.ZipFile(destination, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for row in manifest:
            path = project_root / row['path']
            info = zipfile.ZipInfo(row['path'], date_time=(2026, 12, 9, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100755 << 16 if path.suffix == '.so' else 0o100644 << 16
            zf.writestr(info, path.read_bytes())
        payload = json.dumps({'schema': 'ack3-integrated-source-manifest-v1', 'files': manifest,
                              'scope': 'copied cfs/pipeline/tests with ACK3 default and rebuilt C defaults; frozen external fixtures not included'},
                             ensure_ascii=False, indent=2) + '\n'
        info = zipfile.ZipInfo('ACK3_INTEGRATED_SOURCE_MANIFEST.json', date_time=(2026, 12, 9, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        zf.writestr(info, payload.encode())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--skip-stable-suite', action='store_true', help='development only; final report cannot pass')
    args = ap.parse_args()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    logs = out / 'logs'
    logs.mkdir()
    frozen_before = {rel: sha(PROJECT / rel) for rel in FROZEN}
    if frozen_before != FROZEN:
        raise SystemExit('frozen anchor mismatch before propagation')
    classification = build_inventory_classification()
    (out / 'REFERENCE_CLASSIFICATION.json').write_text(json.dumps(classification, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    report = {
        'schema': 'ack3-isolated-source-propagation-v1', 'started_at': now(),
        'status': 'in_progress', 'out': str(out),
        'reference_classification': {k: v for k, v in classification.items() if k != 'rows'},
        'trees': {}, 'default_path_probes': [],
        'ack3_promoted': False, 'real_agent_results': None,
    }
    (out / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    try:
        with tempfile.TemporaryDirectory(prefix='ack3-source-propagation-') as td:
            temp = Path(td)
            for tree_name, candidate in (('stable', False), ('ack3', True)):
                print(f'BUILD {tree_name}', flush=True)
                project_root = temp / f'{tree_name}_project'
                link_frozen_inputs(project_root, out)
                experiments = project_root / 'experiments'
                default = experiments / 'cfs' / 'symbol' / 'symbol_diff.py'
                shutil.copyfile(STABLE, experiments / 'cfs' / 'symbol' / 'symbol_diff_stable.py')
                if candidate:
                    shutil.copyfile(ACK3, default)
                expected_default = ACK3 if candidate else STABLE
                builds = compile_defaults(project_root, logs / tree_name, relocate=candidate)
                hash_anchor_propagation = propagate_runtime_hash_anchors(project_root, builds) if candidate else {
                    'replacement_count': 0, 'changed_files': [],
                    'scope': 'stable byte-frozen control; original C/SO/default-differ anchors intentionally retained',
                }
                tree = {
                    'candidate': candidate,
                    'default_differ_sha256': sha(default),
                    'expected_default_differ_sha256': sha(expected_default),
                    'stable_backup_sha256': sha(experiments / 'cfs' / 'symbol' / 'symbol_diff_stable.py'),
                    'default_matches_expected': sha(default) == sha(expected_default),
                    'original_runtime_files_unchanged': original_runtime_files_unchanged(project_root),
                    'hash_anchor_propagation': hash_anchor_propagation,
                    'c_builds': builds,
                    'all_c_builds_passed': all(b['returncode'] == 0 and b['warnings'] == 0
                                               and b['old_default_absent_from_binary'] and b['new_default_present_in_binary'] for b in builds),
                    'c_build_count': len(builds),
                    'c_policy': 'relocated and rebuilt eight default-bearing C gates' if candidate else 'frozen copied C/SO gates; compile-time default remains the original stable absolute path',
                }
                if candidate:
                    manifest = source_manifest(project_root)
                    (out / 'ACK3_INTEGRATED_SOURCE_MANIFEST.json').write_text(json.dumps({'schema': 'ack3-integrated-source-files-v1', 'files': manifest}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                    source_zip = out / 'ACK3_INTEGRATED_SOURCE.zip'
                    write_source_zip(project_root, source_zip, manifest)
                    tree['source_files'] = len(manifest)
                    tree['source_zip'] = str(source_zip)
                    tree['source_zip_sha256'] = sha(source_zip)
                report['trees'][tree_name] = tree
                (out / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                if tree_name == 'stable' and args.skip_stable_suite:
                    tree['suite'] = {'skipped': True, 'passed': False}
                else:
                    print(f'TEST {tree_name}', flush=True)
                    tree['suite'] = run_suite(project_root, logs / f'{tree_name}-full-suite.log')
                    print(f'TESTED {tree_name}: {tree["suite"]}', flush=True)
                for case_name, before, after, expected in (
                    ('returned-nested-signature', RETURNED, RETURNED_PARAM, 'admit' if not candidate else 'deny'),
                    ('returned-nested-body-only', RETURNED, RETURNED_BODY, 'admit'),
                ):
                    probe = default_probe(project_root, out / 'probes' / tree_name / case_name,
                                          case_name, before, after, expected, candidate)
                    report['default_path_probes'].append(probe)
                    print(f'PROBE {tree_name} {case_name}: {probe["observed"]}', flush=True)
                tree['default_probes_passed'] = all(p['passed'] for p in report['default_path_probes']
                                                    if p['candidate_tree'] == candidate)
                report['trees'][tree_name] = tree
                (out / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        frozen_after = {rel: sha(PROJECT / rel) for rel in FROZEN}
        report['completed_at'] = now()
        report['frozen_anchors_before'] = frozen_before
        report['frozen_anchors_after'] = frozen_after
        report['frozen_anchors_unchanged'] = frozen_before == frozen_after == FROZEN
        report['versions'] = {'python': sys.version, 'platform': platform.platform(),
                              'libc': platform.libc_ver(), 'gcc': subprocess.run(['gcc', '-dumpfullversion'], capture_output=True, text=True).stdout.strip()}
        stable_tree = report['trees']['stable']
        ack3_tree = report['trees']['ack3']
        report['full_propagation_completed'] = (
            all(t['default_matches_expected'] and t['all_c_builds_passed'] and t['suite'].get('passed') and t['default_probes_passed']
                for t in report['trees'].values())
            and stable_tree['original_runtime_files_unchanged'] and stable_tree['c_build_count'] == 0
            and ack3_tree['c_build_count'] == 8 and not ack3_tree['original_runtime_files_unchanged']
            and ack3_tree['hash_anchor_propagation']['replacement_count'] > 0
            and report['frozen_anchors_unchanged'])
        report['full_campaign_regression_completed'] = all(t['suite'].get('passed') for t in report['trees'].values())
        report['propagation_scope'] = 'stable byte-frozen control plus isolated on-disk ACK3 default runtime, eight rebuilt C compile-time defaults, and explicitly advanced active runtime/test hashes; complete 299-test discovery without differ injection; historical entry points remain frozen; not a promotion or self-contained cold artifact'
        report['status'] = 'passed' if report['full_propagation_completed'] else 'failed'
        report['evidence'] = 'source propagation, real C rebuilds, real default-path LD_PRELOAD writes and full mechanism/fixture tests; not real-agent evidence'
    except Exception as exc:
        report['completed_at'] = now()
        report['status'] = 'failed'
        report['error'] = f'{type(exc).__name__}: {exc}'
        report['frozen_anchors_after'] = {rel: sha(PROJECT / rel) for rel in FROZEN}
        report['frozen_anchors_unchanged'] = report['frozen_anchors_after'] == FROZEN
        (out / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        raise
    (out / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    if report['status'] != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
