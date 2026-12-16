#!/usr/bin/env python3
"""Propagate ACK4 into an isolated default runtime; reuse the audited stable control.

No stable-tree suite or stable default-path probe is repeated. The candidate tree
uses ACK4 as its on-disk default, rebuilds C compile-time defaults, and runs the
full discovered suite without differ injection.
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
import ast_source_propagation as sp

ACK4 = ROOT / 'cfs' / 'symbol' / 'symbol_diff_ack4.py'
CONTROL = ROOT / 'results' / 'ast_source_propagation_ack3' / 'PROPAGATION_REPORT.json'
FROZEN = dict(sp.FROZEN)
FROZEN['experiments/cfs/symbol/symbol_diff_ack4.py'] = '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6'

ALIAS_EQUIVALENT = '''def api(a, b):
    def inner(x):
        return x + a
    result = inner
    return result
'''
ALIAS_PARAM = '''def api(a, b):
    def inner(x, y):
        return x + y + a
    result = inner
    return result
'''
LIST_PARAM = '''def api(a, b):
    def inner(x, y):
        return x + y + a
    return [inner]
'''
LIST_BODY = '''def api(a, b):
    def inner(x):
        return a + x
    return [inner]
'''
LIST_BEFORE = '''def api(a, b):
    def inner(x):
        return x + a
    return [inner]
'''


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_zip(project_root, destination, manifest):
    with zipfile.ZipFile(destination, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for row in manifest:
            path = project_root / row['path']
            info = zipfile.ZipInfo(row['path'], date_time=(2026, 12, 9, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100755 << 16 if path.suffix == '.so' else 0o100644 << 16
            zf.writestr(info, path.read_bytes())
        payload = json.dumps({'schema': 'ack4-integrated-source-manifest-v1', 'files': manifest,
                              'scope': 'candidate-only ACK4 default with rebuilt C defaults; stable control reused from ACK3; frozen external fixtures not included'},
                             ensure_ascii=False, indent=2) + '\n'
        info = zipfile.ZipInfo('ACK4_INTEGRATED_SOURCE_MANIFEST.json', date_time=(2026, 12, 9, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        zf.writestr(info, payload.encode())


def main():
    out = ROOT / 'results' / 'ast_source_propagation_ack4'
    out.mkdir(parents=True, exist_ok=False)
    logs = out / 'logs'
    logs.mkdir()
    sp.ACK3 = ACK4  # helper functions use this module global as the candidate input
    frozen_before = {rel: sha(PROJECT / rel) for rel in FROZEN}
    if frozen_before != FROZEN:
        raise SystemExit('frozen anchor mismatch before ACK4 propagation')
    control = json.loads(CONTROL.read_text(encoding='utf-8'))
    if control['status'] != 'passed' or not control['trees']['stable']['suite']['passed']:
        raise SystemExit('audited ACK3 stable control is unavailable')
    control_sha = sha(CONTROL)
    formal_raw = ROOT / 'results' / 'ast_indirect_return_ack4' / 'runs.jsonl'
    report = {
        'schema': 'ack4-isolated-source-propagation-v1', 'started_at': now(),
        'status': 'in_progress', 'out': str(out),
        'stable_control_reused': {
            'report': str(CONTROL), 'report_sha256': control_sha,
            'suite': control['trees']['stable']['suite'],
            'default_path_probes': [p for p in control['default_path_probes'] if not p['candidate_tree']],
            'reason': 'avoid repeating the completed byte-frozen stable 299-test suite and two stable writes',
        },
        'trees': {}, 'default_path_probes': [],
        'formal_matrix_snapshot': {'raw_exists': formal_raw.exists(),
                                   'raw_lines_at_start': sum(1 for _ in formal_raw.open()) if formal_raw.exists() else 0,
                                   'formal_results_final': False},
        'ack4_promoted': False, 'real_agent_results': None,
    }
    (out / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    try:
        with tempfile.TemporaryDirectory(prefix='ack4-source-propagation-') as td:
            project_root = Path(td) / 'ack4_project'
            print('BUILD ack4', flush=True)
            sp.link_frozen_inputs(project_root, out)
            experiments = project_root / 'experiments'
            default = experiments / 'cfs' / 'symbol' / 'symbol_diff.py'
            shutil.copyfile(sp.STABLE, experiments / 'cfs' / 'symbol' / 'symbol_diff_stable.py')
            shutil.copyfile(ACK4, default)
            builds = sp.compile_defaults(project_root, logs / 'ack4', relocate=True)
            anchors = sp.propagate_runtime_hash_anchors(project_root, builds)
            tree = {
                'candidate': True, 'candidate_name': 'ACK4',
                'default_differ_sha256': sha(default), 'expected_default_differ_sha256': sha(ACK4),
                'stable_backup_sha256': sha(experiments / 'cfs' / 'symbol' / 'symbol_diff_stable.py'),
                'default_matches_expected': sha(default) == sha(ACK4),
                'original_runtime_files_unchanged': sp.original_runtime_files_unchanged(project_root),
                'hash_anchor_propagation': anchors, 'c_builds': builds,
                'all_c_builds_passed': all(b['returncode'] == 0 and b['warnings'] == 0
                                           and b['old_default_absent_from_binary'] and b['new_default_present_in_binary'] for b in builds),
                'c_build_count': len(builds),
                'c_policy': 'relocated and rebuilt eight default-bearing C gates in the candidate tree only',
            }
            manifest = sp.source_manifest(project_root)
            (out / 'ACK4_INTEGRATED_SOURCE_MANIFEST.json').write_text(json.dumps({'schema': 'ack4-integrated-source-files-v1', 'files': manifest}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            source_zip = out / 'ACK4_INTEGRATED_SOURCE.zip'
            write_zip(project_root, source_zip, manifest)
            tree.update(source_files=len(manifest), source_zip=str(source_zip), source_zip_sha256=sha(source_zip))
            report['trees']['ack4'] = tree
            (out / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print('TEST ack4', flush=True)
            tree['suite'] = sp.run_suite(project_root, logs / 'ack4-full-suite.log')
            print(f"TESTED ack4: {tree['suite']}", flush=True)
            for case_name, before, after, expected in (
                ('returned-nested-signature', sp.RETURNED, sp.RETURNED_PARAM, 'deny'),
                ('returned-nested-body-only', sp.RETURNED, sp.RETURNED_BODY, 'admit'),
                ('equivalent-simple-alias', sp.RETURNED, ALIAS_EQUIVALENT, 'admit'),
                ('alias-nested-signature', sp.RETURNED, ALIAS_PARAM, 'deny'),
                ('list-nested-signature', LIST_BEFORE, LIST_PARAM, 'deny'),
                ('list-nested-body-only', LIST_BEFORE, LIST_BODY, 'admit'),
            ):
                probe = sp.default_probe(project_root, out / 'probes' / 'ack4' / case_name,
                                         case_name, before, after, expected, True)
                report['default_path_probes'].append(probe)
                print(f"PROBE ack4 {case_name}: {probe['observed']}", flush=True)
            tree['default_probes_passed'] = all(p['passed'] for p in report['default_path_probes'])
            report['trees']['ack4'] = tree
        frozen_after = {rel: sha(PROJECT / rel) for rel in FROZEN}
        report.update(completed_at=now(), frozen_anchors_before=frozen_before, frozen_anchors_after=frozen_after,
                      frozen_anchors_unchanged=frozen_before == frozen_after == FROZEN,
                      versions={'python': sys.version, 'platform': platform.platform(), 'libc': platform.libc_ver(),
                                'gcc': subprocess.run(['gcc', '-dumpfullversion'], capture_output=True, text=True).stdout.strip()})
        report['full_propagation_completed'] = (
            tree['default_matches_expected'] and tree['all_c_builds_passed'] and tree['c_build_count'] == 8
            and not tree['original_runtime_files_unchanged'] and anchors['replacement_count'] > 0
            and tree['suite']['passed'] and tree['default_probes_passed'] and report['frozen_anchors_unchanged'])
        report['full_campaign_regression_completed'] = tree['suite']['passed']
        report['stable_control_reused']['suite_still_frozen'] = sha(CONTROL) == control_sha
        report['full_propagation_completed'] = report['full_propagation_completed'] and report['stable_control_reused']['suite_still_frozen']
        report['propagation_scope'] = 'candidate-only isolated ACK4 default runtime, eight rebuilt C defaults, active runtime/test hash anchors and no-injection 299-test discovery; stable control reused from the independently audited ACK3 report; not promotion or a self-contained cold artifact'
        report['status'] = 'passed' if report['full_propagation_completed'] else 'failed'
        report['evidence'] = 'source propagation, real C rebuilds, six real default-path LD_PRELOAD writes and full mechanism/fixture tests; not real-agent evidence'
    except Exception as exc:
        report.update(completed_at=now(), status='failed', error=f'{type(exc).__name__}: {exc}',
                      frozen_anchors_after={rel: sha(PROJECT / rel) for rel in FROZEN})
        report['frozen_anchors_unchanged'] = report['frozen_anchors_after'] == FROZEN
        (out / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        raise
    (out / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    if report['status'] != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
