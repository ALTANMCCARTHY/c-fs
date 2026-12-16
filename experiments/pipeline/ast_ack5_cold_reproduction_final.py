#!/usr/bin/env python3
"""Attempt04: final two-tree cold run with one declared fixture-path symlink."""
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
COLD = Path('/tmp/ack5-integrated-source-cold-attempt04')
ALIAS = Path('/tmp/ack5-frozen-fixture-alias-attempt03')
OUT = BASE / 'attempt04'
EXPECTED_ACK5 = base.EXPECTED_ACK5


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def isolated(args: list[str]) -> list[str]:
    shell = '''set -euo pipefail
mount --bind "$1" "$2"
mount -o remount,bind,ro "$2"
test -f "$2/FROZEN_FIXTURE_ALIAS_MARKER.json"
test "$(readlink /tmp/ack5-integrated-source-cold-attempt04/experiments/results/verdict_audit_append)" = "$2/experiments/results/verdict_audit_append"
cd "$3"
exec "$4" "${@:5}"
'''
    return ['unshare', '--user', '--map-root-user', '--mount', 'bash', '-c', shell,
            'ack5-final-cold', str(ALIAS), str(PROJECT), str(COLD / 'experiments'), sys.executable] + args


def main() -> int:
    if OUT.exists() or COLD.exists():
        raise SystemExit('attempt04 paths already exist')
    prior = json.loads((BASE / 'attempt03/COLD_REPRODUCTION_REPORT.json').read_text())
    if not (prior['status'] == 'failed' and prior['suite']['tests_run'] == 299
            and prior['suite']['failed_markers'] == 2):
        raise SystemExit('unexpected attempt03 terminal state')
    OUT.mkdir(parents=True)
    logs = OUT / 'logs'; logs.mkdir()
    shutil.copyfile(__file__, OUT / 'runner_snapshot.py')
    frozen_before = {rel: sha(PROJECT / rel) for rel in base.FROZEN}
    if frozen_before != base.FROZEN:
        raise SystemExit('frozen anchor mismatch')
    report = {
        'schema': 'ack5-final-two-tree-cold-reproduction-v1', 'started_at': base.now(),
        'status': 'in_progress', 'seed': None,
        'randomization': 'no new stochastic experiment; PYTHONHASHSEED=0; frozen tests unchanged',
        'source_zip': str(base.ZIP), 'source_zip_sha256': sha(base.ZIP),
        'cold_code_tree': str(COLD), 'frozen_fixture_alias_tree': str(ALIAS),
        'original_project_access': 'original project hidden by read-only ALIAS; one declared cold fixture symlink resolves only into that alias',
        'source_only_self_contained_claimed': False,
        'new_formal_matrix_writes': 0, 'ack5_promoted': False, 'real_agent_results': None,
        'versions': {'python': sys.version, 'platform': __import__('platform').platform(),
                     'gcc': subprocess.run(['gcc', '-dumpfullversion'], capture_output=True, text=True).stdout.strip()},
        'frozen_anchors_before': frozen_before,
    }

    def save():
        (OUT / 'COLD_REPRODUCTION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')

    save()
    try:
        shutil.copytree(STAGING, COLD)
        (COLD / 'COLD_ORIGIN_MARKER.json').write_text(json.dumps({
            'attempt': '04', 'cold_root': str(COLD), 'role': 'ACK5_integrated_code_and_runtime'}) + '\n')
        fixture_link = COLD / 'experiments/results/verdict_audit_append'
        if fixture_link.exists():
            shutil.rmtree(fixture_link)
        link_target = PROJECT / 'experiments/results/verdict_audit_append'
        fixture_link.symlink_to(link_target, target_is_directory=True)
        report['declared_fixture_symlinks'] = [{
            'path': str(fixture_link), 'target_text': str(link_target),
            'namespace_resolution': str(ALIAS / 'experiments/results/verdict_audit_append'),
            'production_converter_modified': False,
            'outside_root_guard_relaxed': False,
        }]
        manifest = BASE / 'attempt03/FIXTURE_ALIAS_MANIFEST.jsonl'
        rows = [json.loads(x) for x in manifest.read_text().splitlines() if x]

        def alias_mismatches():
            result = []
            for row in rows:
                path = ALIAS / row['path']
                if not path.is_file() or path.stat().st_size != row['bytes'] or sha(path) != row['sha256']:
                    result.append(row['path'])
            return result

        pre = alias_mismatches()
        report['fixture_alias'] = {
            'files': len(rows), 'bytes': sum(r['bytes'] for r in rows),
            'manifest': str(manifest), 'manifest_sha256': sha(manifest),
            'pre_suite_mismatches': pre,
        }
        if pre:
            raise RuntimeError('frozen fixture alias changed before attempt04')
        save()

        default = COLD / 'experiments/cfs/symbol/symbol_diff.py'
        if sha(default) != EXPECTED_ACK5:
            raise RuntimeError('cold default is not ACK5')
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
            replacements[old_source] = new_source; replacements[old_binary] = new_binary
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
        post = alias_mismatches()
        report['fixture_alias']['post_suite_mismatches'] = post
        report['fixture_alias_unchanged'] = not post
        report['frozen_anchors_after'] = {rel: sha(PROJECT / rel) for rel in base.FROZEN}
        report['frozen_anchors_unchanged'] = report['frozen_anchors_after'] == base.FROZEN
        report['final_two_tree_cold_reproduction_passed'] = bool(
            report['c_rebuilds_passed'] and report['default_matches_ack5'] and suite['passed']
            and report['default_probes_passed'] and report['fixture_alias_unchanged']
            and report['frozen_anchors_unchanged'])
        report['status'] = 'passed' if report['final_two_tree_cold_reproduction_passed'] else 'failed'
        report['evidence_boundary'] = ('ACK5 cold source/runtime plus manifested frozen fixtures; not source-only self-containment, '
                                       'not promotion, not surrogate/replay/simulation/real-Agent evidence')
        report['completed_at'] = base.now()
        save()
        print(json.dumps({'status': report['status'], 'fixture_alias_files': len(rows),
                          'fixture_alias_unchanged': report['fixture_alias_unchanged'],
                          'c_rebuilds_passed': report['c_rebuilds_passed'],
                          'default_probes_passed': report['default_probes_passed'],
                          'final_two_tree_cold_reproduction_passed': report['final_two_tree_cold_reproduction_passed'],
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
