#!/usr/bin/env python3
"""Attempt03: two-tree ACK5 cold reproduction after the attempt02 path collision.

COLD contains the ACK5-integrated source and runtime. ALIAS contains frozen
historical fixtures plus the original stable source view. Only ALIAS is mounted
over the original absolute project path during tests, so historical records and
the ACK5 runtime cannot overwrite or impersonate one another.
"""
from __future__ import annotations

import ast_ack5_cold_reproduction as base
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = base.ROOT
PROJECT = base.PROJECT
BASE = ROOT / 'results/ast_ack5_cold_reproduction'
STAGING = Path('/tmp/ack5-integrated-source-cold-attempt02')
COLD = Path('/tmp/ack5-integrated-source-cold-attempt03')
ALIAS = Path('/tmp/ack5-frozen-fixture-alias-attempt03')
OUT = BASE / 'attempt03'
EXPECTED_ACK5 = base.EXPECTED_ACK5
EXPECTED_STABLE = base.FROZEN['experiments/cfs/symbol/symbol_diff.py']


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def isolated(args: list[str]) -> list[str]:
    shell = '''set -euo pipefail
mount --bind "$1" "$2"
mount -o remount,bind,ro "$2"
test -f "$2/FROZEN_FIXTURE_ALIAS_MARKER.json"
cd "$3"
exec "$4" "${@:5}"
'''
    return ['unshare', '--user', '--map-root-user', '--mount', 'bash', '-c', shell,
            'ack5-two-tree-cold', str(ALIAS), str(PROJECT), str(COLD / 'experiments'), sys.executable] + args


def main() -> int:
    if OUT.exists() or COLD.exists() or ALIAS.exists():
        raise SystemExit('attempt03 paths already exist')
    prior = json.loads((BASE / 'attempt02/COLD_REPRODUCTION_REPORT.json').read_text())
    if prior.get('error') != 'RuntimeError: copy hash mismatch experiments/cfs/symbol/symbol_diff.py':
        raise SystemExit('unexpected attempt02 terminal state')
    if not STAGING.is_dir() or sha(STAGING / 'experiments/cfs/symbol/symbol_diff.py') != EXPECTED_ACK5:
        raise SystemExit('attempt02 staging cache is absent or not ACK5-integrated')
    OUT.mkdir(parents=True)
    logs = OUT / 'logs'
    logs.mkdir()
    shutil.copyfile(__file__, OUT / 'runner_snapshot.py')
    frozen_before = {rel: sha(PROJECT / rel) for rel in base.FROZEN}
    if frozen_before != base.FROZEN:
        raise SystemExit('frozen anchor mismatch')
    report = {
        'schema': 'ack5-two-tree-cold-reproduction-v1', 'started_at': base.now(),
        'status': 'in_progress', 'seed': None,
        'randomization': 'no new stochastic experiment; PYTHONHASHSEED=0; frozen tests unchanged',
        'source_zip': str(base.ZIP), 'source_zip_sha256': sha(base.ZIP),
        'cold_code_tree': str(COLD), 'frozen_fixture_alias_tree': str(ALIAS),
        'original_project_access': 'original project hidden by ALIAS; ACK5 code remains at COLD; the two default differs are distinct',
        'staging_provenance': 'attempt02 copied fixture files with per-file source/cold SHA-256 equality checks until the single-tree identity collision',
        'source_only_self_contained_claimed': False,
        'new_formal_matrix_writes': 0, 'ack5_promoted': False, 'real_agent_results': None,
        'versions': {'python': sys.version, 'platform': __import__('platform').platform(),
                     'gcc': subprocess.run(['gcc', '-dumpfullversion'], capture_output=True, text=True).stdout.strip()},
        'frozen_anchors_before': frozen_before,
    }

    def save():
        (OUT / 'COLD_REPRODUCTION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')

    save()

    def copy_file_to_alias(rel: str, origin: str) -> None:
        src = PROJECT / rel
        dst = ALIAS / rel
        if not src.is_file():
            raise FileNotFoundError(src)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if sha(src) != sha(dst):
            raise RuntimeError('fixture alias hash mismatch ' + rel)

    try:
        shutil.copytree(STAGING, COLD)
        (COLD / 'COLD_ORIGIN_MARKER.json').write_text(json.dumps({
            'attempt': '03', 'cold_root': str(COLD), 'role': 'ACK5_integrated_code_and_runtime'}) + '\n')
        shutil.copytree(COLD, ALIAS)
        # Historical absolute paths must see the original code/runtime view, not ACK5.
        for rel in ('experiments/cfs', 'experiments/pipeline', 'experiments/tests'):
            target = ALIAS / rel
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(PROJECT / rel, target)
        (ALIAS / 'COLD_ORIGIN_MARKER.json').unlink(missing_ok=True)
        (ALIAS / 'FROZEN_FIXTURE_ALIAS_MARKER.json').write_text(json.dumps({
            'attempt': '03', 'alias_root': str(ALIAS), 'role': 'frozen_historical_absolute_path_view',
            'stable_default_sha256': EXPECTED_STABLE}) + '\n')
        if sha(ALIAS / 'experiments/cfs/symbol/symbol_diff.py') != EXPECTED_STABLE:
            raise RuntimeError('fixture alias stable default mismatch')
        if sha(COLD / 'experiments/cfs/symbol/symbol_diff.py') != EXPECTED_ACK5:
            raise RuntimeError('cold ACK5 default mismatch')

        # Close any absolute file references not already present in the staging cache.
        def strings(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if isinstance(key, str) and key.startswith(str(PROJECT) + '/'):
                        yield key
                    yield from strings(item)
            elif isinstance(value, list):
                for item in value:
                    yield from strings(item)
            elif isinstance(value, str) and value.startswith(str(PROJECT) + '/'):
                yield value

        scanned = set()
        rounds = []
        for index in range(12):
            added = []
            for path in sorted(ALIAS.rglob('*')):
                if not path.is_file() or path.suffix not in ('.json', '.jsonl'):
                    continue
                rel = path.relative_to(ALIAS).as_posix()
                if rel in scanned:
                    continue
                scanned.add(rel)
                try:
                    objects = ([json.loads(path.read_text())] if path.suffix == '.json'
                               else [json.loads(x) for x in path.read_text().splitlines() if x])
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                for obj in objects:
                    for value in strings(obj):
                        absolute = Path(value)
                        try:
                            rel_target = absolute.relative_to(PROJECT).as_posix()
                        except ValueError:
                            continue
                        target = ALIAS / rel_target
                        if absolute.is_file() and not target.exists():
                            copy_file_to_alias(rel_target, 'recursive_missing_file')
                            added.append(rel_target)
                        elif absolute.is_dir() and not target.exists():
                            for item in sorted(absolute.rglob('*')):
                                if item.is_file():
                                    rel_item = item.relative_to(PROJECT).as_posix()
                                    if not (ALIAS / rel_item).exists():
                                        copy_file_to_alias(rel_item, 'recursive_missing_directory')
                                        added.append(rel_item)
            rounds.append({'round': index + 1, 'added': len(added)})
            if not added:
                break
        else:
            raise RuntimeError('two-tree fixture closure did not converge')

        rows = []
        for path in sorted(ALIAS.rglob('*')):
            if path.is_file():
                rel = path.relative_to(ALIAS).as_posix()
                rows.append({'path': rel, 'bytes': path.stat().st_size, 'sha256': sha(path),
                             'source_absolute_path': str(PROJECT / rel),
                             'evidence_class': 'frozen_fixture_alias_not_new_result'})
        manifest = OUT / 'FIXTURE_ALIAS_MANIFEST.jsonl'
        manifest.write_text(''.join(json.dumps(r, sort_keys=True) + '\n' for r in rows))
        report['fixture_alias'] = {
            'files': len(rows), 'bytes': sum(r['bytes'] for r in rows), 'manifest': str(manifest),
            'manifest_sha256': sha(manifest), 'closure_rounds': rounds,
            'stable_default_sha256': sha(ALIAS / 'experiments/cfs/symbol/symbol_diff.py'),
            'cold_ack5_default_sha256': sha(COLD / 'experiments/cfs/symbol/symbol_diff.py'),
            'source_and_fixture_views_disjoint': True,
        }
        save()

        default = COLD / 'experiments/cfs/symbol/symbol_diff.py'
        new_default = str(default)
        pattern = re.compile(r'"(/[^"\n]+/experiments/cfs/symbol/symbol_diff\.py)"')
        builds = []
        replacements = {}
        sources = sorted((COLD / 'experiments/cfs').rglob('*.c')) + sorted((COLD / 'experiments/tests').rglob('*.c'))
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
                                    '-o', str(binary), str(source), '-ldl'], logs / ('build-' + source.stem + '.log'), timeout=120)
            new_source, new_binary = sha(source), sha(binary)
            replacements[old_source] = new_source
            replacements[old_binary] = new_binary
            data = binary.read_bytes()
            builds.append({'source': source.relative_to(COLD).as_posix(),
                           'original_source_sha256': old_source, 'cold_source_sha256': new_source,
                           'original_binary_sha256': old_binary, 'cold_binary_sha256': new_binary,
                           'returncode': proc['returncode'], 'warnings': sum('warning:' in x for x in proc['stderr'].splitlines()),
                           'old_embedded_defaults': matches, 'new_default': new_default,
                           'old_default_absent': all(x.encode() not in data for x in matches),
                           'new_default_present': new_default.encode() in data,
                           'stable_default_absent': str(ROOT / 'cfs/symbol/symbol_diff.py').encode() not in data})
        report['c_rebuilds'] = builds
        report['c_rebuilds_passed'] = len(builds) == 8 and all(
            b['returncode'] == 0 and b['warnings'] == 0 and b['old_default_absent']
            and b['new_default_present'] and b['stable_default_absent'] for b in builds)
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
        report['hash_anchor_relocation'] = {'replacement_count': replacement_count, 'changed_files': changed}
        report['default_matches_ack5'] = sha(default) == EXPECTED_ACK5
        save()

        env = dict(os.environ)
        for key in ('WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'):
            env.pop(key, None)
        env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONHASHSEED='0', PYTHONNOUSERSITE='1')
        suite = base.run_logged(isolated(['-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test*.py', '-t', '.']),
                                OUT / 'cold-full-suite.log', env=env, timeout=900)
        match = re.search(r'Ran (\d+) tests in ([0-9.]+)s', suite['stderr'])
        suite.update(tests_run=int(match.group(1)) if match else None,
                     ok_marker=bool(re.search(r'^OK$', suite['stderr'], re.M)),
                     failed_markers=len(re.findall(r'^(FAIL|ERROR):', suite['stderr'], re.M)),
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
        probe = base.run_logged(isolated([str(helper), str(COLD), builds[0]['old_embedded_defaults'][0]]),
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
        report['two_tree_fixture_closure_cold_reproduction_passed'] = bool(
            report['c_rebuilds_passed'] and report['default_matches_ack5'] and suite['passed']
            and report['default_probes_passed'] and report['frozen_anchors_unchanged'])
        report['status'] = 'passed' if report['two_tree_fixture_closure_cold_reproduction_passed'] else 'failed'
        report['evidence_boundary'] = ('ACK5 cold code plus a manifested frozen fixture alias; not a source-only self-contained bundle, '
                                       'not promotion, not surrogate/replay/simulation/real-Agent evidence')
        report['completed_at'] = base.now()
        save()
        print(json.dumps({'status': report['status'], 'fixture_alias_files': len(rows),
                          'fixture_alias_bytes': report['fixture_alias']['bytes'],
                          'c_rebuilds_passed': report['c_rebuilds_passed'],
                          'default_probes_passed': report['default_probes_passed'],
                          'two_tree_fixture_closure_cold_reproduction_passed': report['two_tree_fixture_closure_cold_reproduction_passed'],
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
