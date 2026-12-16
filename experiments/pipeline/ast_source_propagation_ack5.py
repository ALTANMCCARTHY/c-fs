#!/usr/bin/env python3
"""Propagate ACK5 into an isolated default runtime after formal matrix audit.

No stable suite or historical arm is repeated. The candidate tree alone uses
ACK5 as its on-disk default, rebuilds eight C defaults, runs the discovered
299-test suite without injection, and performs eighteen real default-path writes.
This is isolated propagation evidence, not promotion or a cold artifact.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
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

ACK4 = ROOT / 'cfs/symbol/symbol_diff_ack4.py'
ACK5 = ROOT / 'cfs/symbol/symbol_diff_ack5.py'
CONTROL = ROOT / 'results/ast_source_propagation_ack3/PROPAGATION_REPORT.json'
FORMAL = ROOT / 'results/ast_ack5_formal/attempt01'
BOUNDARY_PLAN = ROOT / 'results/ast_ack5_boundary_probe/BOUNDARY_PLAN.json'
ACK4_PREREG = ROOT / 'results/ast_indirect_return_ack4/PREREGISTRATION.json'
OUT = ROOT / 'results/ast_source_propagation_ack5'
FROZEN = dict(sp.FROZEN)
FROZEN.update({
    'experiments/cfs/symbol/symbol_diff_ack4.py': '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6',
    'experiments/cfs/symbol/symbol_diff_ack5.py': 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1',
    'experiments/results/ast_indirect_return_ack4/runs.jsonl': '4551b291d26e04a94bcb24ebfc21667dc73928e3c21aac9abeb8a41068d658cd',
    'experiments/results/ast_ack5_boundary_probe/runs.jsonl': '6f1afde1724204205a9c44250c1a6bcb7a552b4a0bc1ebd26cfbaf0a309ec4ed',
    'paper/main.pdf': '74c8ff68bd26c5bad0b4964b5e82a0f2aea324bdbcd611abd7eee569b4002f95',
    'paper/main.tex': '2b68def0bcd8e044fb899ae97a688a8170401e4e43608ae8fdae5f699e664f07',
    '论文初稿_零配合多Agent写时协调.md': '2b274a00df63a4df57cc128e11502438af6bc09376b22ace707d8070b69e5475',
})


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_zip(project_root: Path, destination: Path, manifest: list[dict]) -> None:
    with zipfile.ZipFile(destination, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for row in manifest:
            path = project_root / row['path']
            info = zipfile.ZipInfo(row['path'], date_time=(2026, 12, 9, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100755 << 16 if path.suffix == '.so' else 0o100644 << 16
            zf.writestr(info, path.read_bytes())
        payload = json.dumps({
            'schema': 'ack5-integrated-source-manifest-v1', 'files': manifest,
            'scope': 'candidate-only ACK5 default with rebuilt C defaults; stable control reused; frozen external fixtures not included',
        }, ensure_ascii=False, indent=2) + '\n'
        info = zipfile.ZipInfo('ACK5_INTEGRATED_SOURCE_MANIFEST.json', date_time=(2026, 12, 9, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        zf.writestr(info, payload.encode())


def selected_probes() -> list[tuple[str, str, str, str]]:
    old = {c['name']: c for c in json.loads(ACK4_PREREG.read_text())['cases']}
    boundary = {c['name']: c for c in json.loads(BOUNDARY_PLAN.read_text())['cases']}
    names = [
        ('old', 'direct-returned-added-parameter'),
        ('old', 'direct-returned-body-only'),
        ('old', 'alias-renamed-same-target'),
        ('old', 'aliased-return-added-parameter'),
        ('old', 'list-return-added-parameter'),
        ('old', 'container-return-body-only'),
        ('boundary', 'constant-key-alias-to-literal'),
        ('boundary', 'constant-key-alias-added-parameter'),
        ('boundary', 'repeated-same-target-added-parameter'),
        ('boundary', 'identity-call-body-only'),
        ('boundary', 'identity-call-added-parameter'),
        ('boundary', 'set-body-only'),
        ('boundary', 'set-added-parameter'),
        ('boundary', 'dynamic-key-added-parameter'),
        ('boundary', 'list-star-tail-added-parameter'),
        ('boundary', 'list-star-tail-body-only'),
        ('boundary', 'dict-post-unpack-body-only'),
        ('boundary', 'parse-error-fails-closed'),
    ]
    result = []
    for group, name in names:
        c = (old if group == 'old' else boundary)[name]
        assert c['expected'] in ('admit', 'deny')
        result.append((group + ':' + name, c['before'], c['after'], c['expected']))
    return result


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=False)
    logs = OUT / 'logs'
    logs.mkdir()
    formal_summary = json.loads((FORMAL / 'summary.json').read_text())
    formal_audit = json.loads((FORMAL / 'audit.json').read_text())
    if not (formal_summary['status'] == 'passed' and formal_summary['real_gated_writes'] == 1800
            and formal_audit['status'] == 'passed'):
        raise SystemExit('formal ACK5 matrix and independent audit must pass before propagation')
    FROZEN.update({
        'experiments/results/ast_ack5_formal/attempt01/runs.jsonl': formal_summary['raw_sha256'],
        'experiments/results/ast_ack5_formal/attempt01/summary.json': sha(FORMAL / 'summary.json'),
        'experiments/results/ast_ack5_formal/attempt01/audit.json': sha(FORMAL / 'audit.json'),
    })
    frozen_before = {rel: sha(PROJECT / rel) for rel in FROZEN}
    if frozen_before != FROZEN:
        raise SystemExit('frozen anchor mismatch before ACK5 propagation')
    control = json.loads(CONTROL.read_text())
    if control['status'] != 'passed' or not control['trees']['stable']['suite']['passed']:
        raise SystemExit('audited stable control unavailable')
    control_sha = sha(CONTROL)
    sp.ACK3 = ACK5  # shared helper uses this global as the candidate hash target
    report = {
        'schema': 'ack5-isolated-source-propagation-v1', 'started_at': now(),
        'status': 'in_progress', 'out': str(OUT),
        'formal_matrix_required': {
            'summary_sha256': sha(FORMAL / 'summary.json'), 'audit_sha256': sha(FORMAL / 'audit.json'),
            'raw_sha256': sha(FORMAL / 'runs.jsonl'), 'real_gated_writes': 1800,
            'formal_results_final': True,
        },
        'stable_control_reused': {
            'report': str(CONTROL), 'report_sha256': control_sha,
            'suite': control['trees']['stable']['suite'],
            'default_path_probes': [p for p in control['default_path_probes'] if not p['candidate_tree']],
            'reason': 'avoid repeating the completed byte-frozen stable 299-test suite and two stable writes',
        },
        'trees': {}, 'default_path_probes': [], 'ack5_promoted': False, 'real_agent_results': None,
    }
    (OUT / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    try:
        with tempfile.TemporaryDirectory(prefix='ack5-source-propagation-') as td:
            project_root = Path(td) / 'ack5_project'
            print('BUILD ack5', flush=True)
            sp.link_frozen_inputs(project_root, OUT)
            experiments = project_root / 'experiments'
            default = experiments / 'cfs/symbol/symbol_diff.py'
            shutil.copyfile(sp.STABLE, experiments / 'cfs/symbol/symbol_diff_stable.py')
            shutil.copyfile(ACK5, default)
            builds = sp.compile_defaults(project_root, logs / 'ack5', relocate=True)
            anchors = sp.propagate_runtime_hash_anchors(project_root, builds)
            tree = {
                'candidate': True, 'candidate_name': 'ACK5',
                'default_differ_sha256': sha(default), 'expected_default_differ_sha256': sha(ACK5),
                'stable_backup_sha256': sha(experiments / 'cfs/symbol/symbol_diff_stable.py'),
                'default_matches_expected': sha(default) == sha(ACK5),
                'original_runtime_files_unchanged': sp.original_runtime_files_unchanged(project_root),
                'hash_anchor_propagation': anchors, 'c_builds': builds,
                'all_c_builds_passed': all(b['returncode'] == 0 and b['warnings'] == 0
                                           and b['old_default_absent_from_binary'] and b['new_default_present_in_binary'] for b in builds),
                'c_build_count': len(builds),
                'c_policy': 'relocated and rebuilt eight default-bearing C gates in candidate tree only',
            }
            manifest = sp.source_manifest(project_root)
            (OUT / 'ACK5_INTEGRATED_SOURCE_MANIFEST.json').write_text(json.dumps({
                'schema': 'ack5-integrated-source-files-v1', 'files': manifest}, ensure_ascii=False, indent=2) + '\n')
            source_zip = OUT / 'ACK5_INTEGRATED_SOURCE.zip'
            write_zip(project_root, source_zip, manifest)
            tree.update(source_files=len(manifest), source_zip=str(source_zip), source_zip_sha256=sha(source_zip))
            report['trees']['ack5'] = tree
            (OUT / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
            print('TEST ack5', flush=True)
            tree['suite'] = sp.run_suite(project_root, logs / 'ack5-full-suite.log')
            print(f"TESTED ack5: {tree['suite']}", flush=True)
            for case_name, before, after, expected in selected_probes():
                probe = sp.default_probe(project_root, OUT / 'probes' / 'ack5' / case_name.replace(':', '__'),
                                         case_name, before, after, expected, True)
                report['default_path_probes'].append(probe)
                print(f"PROBE ack5 {case_name}: {probe['observed']}", flush=True)
            tree['default_probes_passed'] = (len(report['default_path_probes']) == 18
                                             and all(p['passed'] for p in report['default_path_probes']))
            report['trees']['ack5'] = tree
        frozen_after = {rel: sha(PROJECT / rel) for rel in FROZEN}
        report.update(
            completed_at=now(), frozen_anchors_before=frozen_before, frozen_anchors_after=frozen_after,
            frozen_anchors_unchanged=frozen_before == frozen_after == FROZEN,
            versions={'python': sys.version, 'platform': platform.platform(), 'libc': platform.libc_ver(),
                      'gcc': subprocess.run(['gcc', '-dumpfullversion'], capture_output=True, text=True).stdout.strip()})
        report['stable_control_reused']['suite_still_frozen'] = sha(CONTROL) == control_sha
        report['full_propagation_completed'] = (
            tree['default_matches_expected'] and tree['all_c_builds_passed'] and tree['c_build_count'] == 8
            and not tree['original_runtime_files_unchanged'] and anchors['replacement_count'] > 0
            and tree['suite']['passed'] and tree['default_probes_passed']
            and report['frozen_anchors_unchanged'] and report['stable_control_reused']['suite_still_frozen'])
        report['full_campaign_regression_completed'] = tree['suite']['passed']
        report['propagation_scope'] = 'candidate-only isolated ACK5 default runtime after formal matrix audit; eight rebuilt C defaults, active hash anchors, no-injection 299-test discovery and eighteen real default-path writes; stable control reused; not promotion or a self-contained cold artifact'
        report['status'] = 'passed' if report['full_propagation_completed'] else 'failed'
        report['evidence'] = 'isolated source propagation, real C rebuilds, eighteen real default-path LD_PRELOAD writes and full mechanism/fixture tests; not real-Agent evidence'
    except Exception as exc:
        report.update(completed_at=now(), status='failed', error=f'{type(exc).__name__}: {exc}',
                      frozen_anchors_after={rel: sha(PROJECT / rel) for rel in FROZEN})
        report['frozen_anchors_unchanged'] = report['frozen_anchors_after'] == FROZEN
        (OUT / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        raise
    (OUT / 'PROPAGATION_REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    if report['status'] != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
