#!/usr/bin/env python3
"""Full-suite rerun on the verified attempt04 cold tree after a transient failure."""
import ast_ack5_cold_reproduction as base
import ast_ack5_cold_reproduction_final as final
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

BASE = base.ROOT / 'results/ast_ack5_cold_reproduction'
OUT = BASE / 'attempt05'
COLD = Path('/tmp/ack5-integrated-source-cold-attempt04')
ALIAS = Path('/tmp/ack5-frozen-fixture-alias-attempt03')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    prior = json.loads((BASE / 'attempt04/COLD_REPRODUCTION_REPORT.json').read_text())
    copy_failure = json.loads((OUT / 'COLD_REPRODUCTION_REPORT.json').read_text())
    targeted = json.loads((BASE / 'attempt04/targeted_recheck/TARGETED_RECHECK.json').read_text())
    if not (prior['status'] == 'failed' and prior['suite']['failed_markers'] == 1
            and targeted['passed_runs'] == 3 and 'No space left on device' in copy_failure['error']):
        raise SystemExit('rerun prerequisites do not match preserved evidence')
    report_path = OUT / 'RERUN_REPORT.json'
    if report_path.exists():
        raise SystemExit('rerun report already exists')
    shutil.copyfile(__file__, OUT / 'full_suite_rerun_runner.py')
    report = {
        'schema': 'ack5-cold-full-suite-rerun-v1', 'started_at': base.now(), 'status': 'in_progress',
        'seed': None, 'randomization': 'same frozen tests; PYTHONHASHSEED=0; no new stochastic experiment',
        'cold_code_tree': str(COLD), 'frozen_fixture_alias_tree': str(ALIAS),
        'fresh_tree': False, 'new_process_full_suite': True,
        'attempt04_failure_preserved': True, 'attempt04_failed_markers': 1,
        'attempt05_copy_failure_preserved': True, 'targeted_recheck_passed': '3/3',
        'source_only_self_contained_claimed': False, 'new_formal_matrix_writes': 0,
        'ack5_promoted': False, 'real_agent_results': None,
        'frozen_anchors_before': {rel: sha(base.PROJECT / rel) for rel in base.FROZEN},
    }

    def save():
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')

    save()
    builds = prior['c_rebuilds']
    build_ok = len(builds) == 8
    for row in builds:
        source = COLD / row['source']; binary = source.with_suffix('.so')
        build_ok = build_ok and sha(source) == row['cold_source_sha256'] and sha(binary) == row['cold_binary_sha256']
    report['attempt04_rebuilds_verified_before_rerun'] = build_ok
    if not build_ok:
        raise SystemExit('attempt04 cold build hash mismatch')
    manifest = BASE / 'attempt03/FIXTURE_ALIAS_MANIFEST.jsonl'
    rows = [json.loads(x) for x in manifest.read_text().splitlines() if x]

    def alias_mismatches():
        bad = []
        for row in rows:
            path = ALIAS / row['path']
            if not path.is_file() or path.stat().st_size != row['bytes'] or sha(path) != row['sha256']:
                bad.append(row['path'])
        return bad

    report['fixture_alias_files'] = len(rows)
    report['fixture_alias_pre_mismatches'] = alias_mismatches()
    if report['fixture_alias_pre_mismatches']:
        raise SystemExit('fixture alias mismatch before rerun')
    save()
    env = dict(os.environ)
    for key in ('WG_SYMBOL_DIFF', 'LD_PRELOAD', 'PYTHONPATH'):
        env.pop(key, None)
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONHASHSEED='0', PYTHONNOUSERSITE='1')
    suite = base.run_logged(final.isolated(['-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test*.py', '-t', '.']),
                            OUT / 'cold-full-suite-rerun.log', env=env, timeout=900)
    match = re.search(r'Ran (\d+) tests in ([0-9.]+)s', suite['stderr'])
    suite.update(tests_run=int(match.group(1)) if match else None,
                 ok_marker=bool(re.search(r'^OK$', suite['stderr'], re.M)),
                 failed_markers=len(re.findall(r'^(FAIL|ERROR):', suite['stderr'], re.M)))
    suite['passed'] = suite['returncode'] == 0 and suite['tests_run'] == 299 and suite['ok_marker']
    report['suite'] = suite
    report['fixture_alias_post_mismatches'] = alias_mismatches()
    report['fixture_alias_unchanged'] = not report['fixture_alias_post_mismatches']
    report['frozen_anchors_after'] = {rel: sha(base.PROJECT / rel) for rel in base.FROZEN}
    report['frozen_anchors_unchanged'] = report['frozen_anchors_after'] == base.FROZEN
    report['default_probe_evidence_reused_not_rerun'] = {
        'attempt04_probes_passed': prior['default_probes_passed'],
        'log': str(BASE / 'attempt04/cold-default-probes.log'),
        'log_sha256': sha(BASE / 'attempt04/cold-default-probes.log'),
    }
    report['final_cold_reproduction_passed'] = bool(suite['passed'] and build_ok
        and prior['default_probes_passed'] and report['fixture_alias_unchanged'] and report['frozen_anchors_unchanged'])
    report['status'] = 'passed' if report['final_cold_reproduction_passed'] else 'failed'
    report['evidence_boundary'] = ('fresh full-suite process on the verified attempt04 cold tree; attempt04 failure and attempt05 copy failure retained; '
                                   'not source-only self-containment, promotion, or real-Agent evidence')
    report['completed_at'] = base.now()
    save()
    print(json.dumps({'status': report['status'], 'tests_run': suite['tests_run'],
                      'failed_markers': suite['failed_markers'], 'seconds': suite['seconds'],
                      'suite_log_sha256': suite['log_sha256'], 'fixture_alias_unchanged': report['fixture_alias_unchanged'],
                      'frozen_anchors_unchanged': report['frozen_anchors_unchanged'],
                      'final_cold_reproduction_passed': report['final_cold_reproduction_passed'],
                      'completed_at': report['completed_at']}, indent=2))
    return 0 if report['status'] == 'passed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
